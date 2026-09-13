# Postgres out of Cloud SQL into a Docker container — Design

**Status:** Decisions D1-D5 taken 2026-09-13; implementing
**Date:** 2026-09-13
**Owner:** Daryl
**Related:**
- `docs/architecture.md`, `docs/docker-services.md` (current Cloud SQL wiring)
- `2026-09-12-cdc-replica-feeds-design.md` (the `batch_feeds` schema this must carry intact)
- Azure transition (later; this design is the first half of that move)

## Goal

Replace the two Cloud SQL PostgreSQL databases Control Tower uses — `ct_config` (all configuration) and `ct_data` (accumulator values, entity state, Postgres-targeted feed tables) — with a single Postgres 18 container in the existing Docker Compose stack, seeded from the current Cloud SQL contents. Every service that talks to Postgres gains a plain host/port connection path; the Cloud SQL Connector path stays available for rollback and is removed later.

This is a stepping stone: the same plain-connection path and the same seed scripts are what the later move to Azure Database for PostgreSQL will use. Nothing here should be Docker-specific except the container definition itself.

## Non-goals

- Changing any table, column or the API. The schema moves byte-for-byte.
- Migrating `ct_events` (the third database on the instance, used only by the undeployed Snowflake/Postgres event-store sinks). It is not read by anything running.
- High availability, replication or managed backups. A single container with a named volume and a dump script is the transitional posture; Azure supplies the rest later.
- Deleting anything from Cloud SQL. It is left untouched and read-only-by-convention until the Azure cutover confirms nothing else needs it.

## What is actually there (measured 2026-09-13)

| | `ct_config` | `ct_data` |
|---|---|---|
| Server | PostgreSQL **18.1**, UTF8, no extensions | same instance |
| Size | 17 MB, 23 tables, 6 sequences | 222 MB, 19 tables (12 in `public`, 7 in `dashboards`), 1 sequence |
| Largest | `batch_feed_runs` 5,442 rows (5.7 MB), `batch_feed_columns` 3,705 | `location` 353,290 rows (104 MB), `item_master` 106,950 (54 MB), `item_pack`, `item_vendor`, `trader`, `pick_slot`, `customer`, `employee`, `vendor`, `validvaldsc`, `section` — 11 tables, ~215 MB, all **stale Postgres-target copies** of batch feeds that now target ClickHouse |
| Control Tower's own live data | everything except the four below | `accumulator_values` (11 rows), `entities` (1 row) |
| Tables from **unmerged branches** of this repo | `connections`, `api_clients`, `api_datasets`, `app_settings` (`feat/ct-query-api`, `feat/named-connections`) | — |
| Tables **not from this repo** | — | schema `dashboards` (7 tables, own `alembic_version = 001`, all empty except the version row) |
| Owners | `csnx` | `csnx` |
| Other roles with grants | none | `ct_reader`: `SELECT` on 13 `public` tables |
| Active sessions | 6 × `csnx` (our services) | 1 × `csnx` |

Two consequences shape the design: the dump must be **whole-database** (not model-driven) so branch tables and the foreign `dashboards` schema survive; and `ct_reader`'s grants say something outside Control Tower reads `ct_data` today.

## Architecture

```
before                                        after
                                              ┌──────────────────────────────┐
ct-api ─┐  Cloud SQL Connector (IAM via       │ postgres  (postgres:18-alpine)│
ct-batch─┼─ service-account JSON) ──► Cloud   │   ct_config   ct_data          │
ct-accum─┤                            SQL     │   role csnx (DB_PASSWORD)      │
ct-entity┘                            18.1    │   volume pgdata                │
                                              │   127.0.0.1:5432 for psql/GUIs │
                                              └──────────────▲───────────────┘
                                          plain asyncpg / pg8000 over the compose network
                                          PG_HOST=postgres  (same env shape Azure will use)

seeds:  scripts/pg_dump_cloud.sh  ──proxy container + pg_dump 18──►  postgres/seed/ct_config.sql (git)
                                                                      postgres/seed/ct_data.sql   (git; 2 tables)
        postgres/init/*.sh  run once on an empty volume: create role + databases, restore seeds
```

## Design decisions

### 1. One container, Postgres 18, both databases

`postgres:18-alpine` — Cloud SQL is 18.1, so `pg_dump`/`pg_restore` are the same major and the seed loads without translation. Two databases in one instance, exactly as today, so no connection string changes its database name. Named volume `pgdata`; port published on **`127.0.0.1:5432` only** (replaces the Cloud SQL Auth Proxy on 5555 for psql, GUIs and Alembic).

Role `csnx` is created with the **existing `DB_PASSWORD`** so no service needs a new secret during the move; rotate it once Cloud SQL is decommissioned. The superuser password is a new `.env` entry, `PG_SUPERUSER_PASSWORD`, used only by the entrypoint.

### 2. Seeds are whole-database dumps, split by what belongs in git

`scripts/pg_dump_cloud.sh` needs no host tooling: it runs `gcr.io/cloud-sql-connectors/cloud-sql-proxy` (with the existing service-account JSON) and `postgres:18-alpine` (`pg_dump`) as two containers on a throwaway network, and writes:

| File | Format | In git? | Why |
|---|---|---|---|
| `postgres/seed/ct_config.sql` | plain SQL, `--no-owner --no-privileges`, schema + data | **yes** (a few MB) | It *is* the configuration. Reviewable in diffs; loads into any Postgres, including Azure at a lower major if that is ever needed. |
| `postgres/seed/ct_data.sql` | plain SQL, `--no-owner --no-privileges`, schema + data, **excluding** the 11 stale batch-target tables and the `dashboards` schema | **yes** (kilobytes) | What remains is Control Tower's own state: `accumulator_values` (11 rows) and `entities` (1 row). Feeds that target Postgres recreate their tables on first run. |
| `postgres/seed/ct_config_connections.sql` | data-only dump of `public.connections` | **no** (`.gitignore`) | The named-connections table stores Fernet-encrypted DB2, Cloud SQL and ClickHouse Cloud credentials. Ciphertext does not belong in git; the committed `ct_config.sql` carries the table's schema only and init restores this file when the checkout has it. |
| `postgres/seed/manifest.txt` | table → row count, both databases, dump timestamp | yes | Ground truth for the post-restore verification. |

`--no-owner --no-privileges` means the local `csnx` owns everything and no `GRANT ... TO ct_reader` is replayed (decision 6 covers the reader). Sequences and their current values are part of the dump, so ids continue where Cloud SQL left off — important for `batch_feed_runs.id` and `accumulator_values.id`.

The dump script excludes the 11 stale batch-target tables (`--exclude-table`) and the `dashboards` schema (`--exclude-schema`) from `ct_data` (decisions 7 and 8). Both seeds are plain SQL, so the same two files load into Azure later with `psql -f`, at any supported major version.

### 3. First-boot initialisation, idempotent by construction

`postgres/init/` is mounted at `/docker-entrypoint-initdb.d`. The image runs it **only when the data volume is empty**, so re-running `docker compose up` never re-seeds; a deliberate reset is `docker compose down -v postgres` (or removing the volume) then `up`.

- `01_roles_databases.sh` — `CREATE ROLE csnx LOGIN PASSWORD '$DB_PASSWORD'`; `CREATE DATABASE ct_config OWNER csnx`; `CREATE DATABASE ct_data OWNER csnx`. Optionally `ct_reader` (decision 6).
- `02_restore.sh` — for each database: `psql -v ON_ERROR_STOP=1 -U csnx -d <db> -f /seed/<db>.sql` if the file exists; log and skip if it does not. `ON_ERROR_STOP` makes a bad seed fail the container loudly rather than start half-loaded.

### 4. A plain-connection path in every service, selected by `PG_HOST`

The five Postgres clients each keep their driver and get one branch: **if `PG_HOST` is set, connect directly; otherwise use the Cloud SQL Connector as today.** Same `DB_USER`, `DB_PASSWORD`, `DB_NAME` variables; new `PG_HOST`, `PG_PORT` (default `5432`), `PG_SSLMODE` (default `disable` locally; `require` for Azure).

| Service | Driver | Change |
|---|---|---|
| `ct_api` (`app/db.py`, `app/api/routes/entities.py`) | SQLAlchemy async + asyncpg | `Settings` gains `pg_host/pg_port/pg_sslmode` and two URL properties, `database_url` (ct_config) and `ct_data_url`; `create_async_engine(url)` when `pg_host` is set, the `async_creator` path otherwise. `alembic/env.py` already references `settings.database_url`, which **does not exist today** — Alembic is currently broken; this fixes it. |
| `ct_batch/db.py` | pg8000 | `pg8000.connect(host, port, user, password, database, ssl_context)` when `PG_HOST` set |
| `ct_accumulator/db.py`, `ct_entity/db.py` | pg8000 | same, identical modules |
| `ct_event_store/sinks/postgres.py` | pg8000 | same, for consistency (sink is not deployed) |

The connector dependencies and the credential-file mounts are **left in place through the transition** so rollback is an env change; a later cleanup task removes `cloud-sql-python-connector`, `GOOGLE_APPLICATION_CREDENTIALS` and the JSON mount from every service — that cleanup is naturally part of the Azure move.

### 5. Compose wiring

New service `postgres` with `pg_isready` healthcheck. `ct-api`, `ct-batch`, `ct-accumulator`, `ct-entity` gain `PG_HOST: postgres` and `depends_on: postgres: condition: service_healthy`, and lose `CLOUD_SQL_INSTANCE` and the credentials mount. Nothing else in the stack touches Postgres (`cdc-service`, the replica writers, `ct-writer`, `ct-router`, `ct-event-store-clickhouse` all go through the API or ClickHouse).

### 6. The external reader (`ct_reader`) — decided: stays on Cloud SQL

`ct_reader` has `SELECT` on 13 `ct_data` tables and can connect to both databases. Something — a BI tool, a report, another team's job — reads `ct_data` from Cloud SQL. Options: (a) leave Cloud SQL `ct_data` alive for that reader until Azure (default: it costs nothing to keep and nothing in this design deletes it); (b) recreate `ct_reader` locally with the same grants and give the reader `localhost:5432` — only sensible if the reader runs on this machine; (c) find the owner and move them to ClickHouse, where the same tables now live and are fresher. **Decided (a).** `ct_reader` is not recreated locally; the tables it reads are not migrated (decision 7), so whatever consumes them keeps reading the Cloud SQL copy until the Azure move resolves it.

### 7. The stale batch-target tables — decided: excluded

Eleven `ct_data` tables (~215 MB) are August copies of DB2 tables whose feeds now target ClickHouse; nothing in Control Tower reads them. **Decided: excluded.** Local `ct_data` is an *alternative target* for batch feeds, not an archive of old runs; a feed pointed at Postgres recreates its table on its first run (`auto_create_target`). Dropping the 11 tables is also what makes the `ct_data` seed small enough to commit.

### 8. The `dashboards` schema — decided: not migrated

Not from this repo, empty apart from its Alembic version row. **Decided: not migrated** (`--exclude-schema=dashboards`). It is not this repo's and nothing here reads it; it stays on Cloud SQL with the rest of what is left behind.

### 9. Alembic gets a real baseline

With a database this project fully owns, initialise Alembic properly: `alembic stamp 002` after the restore, so `alembic upgrade head` becomes the schema path forward and the lifespan `ALTER`s in `main.py` can stop growing. `alembic.ini`'s placeholder URL is replaced by the env-driven `settings.database_url`.

### 10. Azure-readiness is the point

Azure Database for PostgreSQL Flexible Server is plain Postgres over TLS. Everything here is reused: set `PG_HOST` to the Azure host, `PG_SSLMODE=require`, load `postgres/seed/*.sql` with `psql` (or a fresh dump from the container with the same script pointed at `localhost:5432`). One check to make **before** committing to the Azure timeline: Flexible Server's supported majors at that date — if 18 is not yet offered, the plain-SQL `ct_config.sql` loads fine into 16/17, and `ct_data` should be re-dumped as plain SQL too.

## Cutover runbook (Phase 4 of the plan)

1. **Freeze writers.** `docker compose stop ct-api ct-config ct-ui ct-batch ct-accumulator ct-entity`. `cdc-service` and the replica writers keep running on cached config (they refresh from the API and tolerate its absence); nothing else writes Postgres.
2. **Dump.** `scripts/pg_dump_cloud.sh` → `postgres/seed/ct_config.sql`, `ct_data.sql`, `manifest.txt`. About a minute.
3. **Start Postgres.** `docker compose up -d postgres` on an empty volume; init creates the role, both databases, and restores. `docker compose logs postgres` ends with `database system is ready to accept connections` after the restore, not before.
4. **Verify.** `scripts/pg_verify.py` compares every table's row count against `manifest.txt` and checks sequences are past their max ids. Zero differences or stop.
5. **Switch.** `docker compose up -d` (compose already carries `PG_HOST`). `ct-api` healthy → `GET /api/v1/batch-feeds` returns 123 → `ct-batch` schedules 121 cron feeds → `cdc-service` logs `Loaded 5 active CDC mappings` and `2 enabled cdc replica feeds` on its next refresh → both replica writers `Loaded 2 enabled cdc feeds` → Config UI lists feeds, `ct-ui` shows the 3 Atlas boards → `ct-accumulator` next write lands in local `ct_data.accumulator_values`.
6. **Rollback** (any step fails): `git checkout -- docker-compose.yml && docker compose up -d`. Cloud SQL was never written to during the freeze, so it is exactly where it was.
7. **Afterwards.** Cloud SQL untouched; `docs/` and `CLAUDE.md` updated; `alembic stamp 002`; first `scripts/pg_backup.sh` run.

Total planned downtime for the UI/API: about ten minutes. CDC capture, the replica stream and ClickHouse are unaffected throughout.

## Guarantees and failure modes

| Failure | Effect | Recovery |
|---|---|---|
| Dump fails (proxy auth, network) | Nothing changed anywhere | Fix, rerun; services still on Cloud SQL |
| Restore fails mid-way | `postgres` container exits non-zero (`ON_ERROR_STOP`) | `docker compose down -v postgres`, fix seed, `up` |
| Verify shows a count mismatch | Stop before switching | Re-dump (a write slipped in before the freeze) |
| A service can't connect after switch | It crash-loops; others unaffected | Rollback step 6, or fix `PG_HOST`/password |
| Something outside CT reads `ct_data` (decision 6) | It keeps reading Cloud SQL, which stops changing | Decide (a)/(b)/(c) before or after; nothing breaks immediately |
| Volume lost | Local data since cutover gone | Restore latest `scripts/pg_backup.sh` dump; both seeds are in git |

## Testing

- Unit: URL/connection-parameter builders in each service (`PG_HOST` set vs unset; `sslmode`), `ct_api` `Settings.database_url` / `ct_data_url` — pytest, no I/O.
- Scripts: `pg_dump_cloud.sh` run for real (Phase 3 rehearsal) and `pg_verify.py` against a restore.
- Rehearsal before cutover: start `postgres` from a real dump on a **side compose project or port**, run `pg_verify.py`, run one `ct-api` container against it with `PG_HOST` overridden and hit `/api/v1/batch-feeds`. Only then Phase 4.
- Existing suites (`ct_batch` 41, `ct_replica_writer` 33, `ct_csnx`) unchanged and green.

## Decisions (taken 2026-09-13)

1. **D1** `ct_reader` is **not** recreated locally; Cloud SQL `ct_data` stays for whatever reads it.
2. **D2** The 11 stale batch-target tables are **not** migrated; feeds re-create Postgres targets on demand.
3. **D3** The `dashboards` schema is **not** migrated.
4. **D4** `ct_config.sql` is committed to git including `batch_feed_runs` history; `ct_data.sql` (12 rows) too.
5. **D5** The local `csnx` role reuses `DB_PASSWORD`; rotate after Cloud SQL is retired.
6. Connector code and credential mounts are kept until the Azure cleanup.
7. Port 5432 is bound to `127.0.0.1` only.
8. `ct_events` is not migrated.

## Alternatives considered

- **Model-driven seed (`create_all` + fixture JSON).** Rejected: would silently drop the branch tables, the `dashboards` schema, sequence positions and run history. A whole-database dump is the only faithful copy.
- **Keep Cloud SQL and just add the container for dev.** Rejected: the stated direction is out of Google now; two live copies of config diverge within a day.
- **Logical replication Cloud SQL → container.** Rejected: over-engineering for 17 MB + 222 MB and a ten-minute window.
- **Bind-mount a host directory instead of a named volume.** Rejected on Windows: Postgres on a bind mount through the Docker Desktop VM has permission and fsync pitfalls; a named volume behaves.
