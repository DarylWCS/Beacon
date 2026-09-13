# Postgres container

Control Tower's two PostgreSQL databases run in the `postgres` compose service
(`postgres:18-alpine`, named volume `pgdata`), replacing Cloud SQL. Design and
runbook: `docs/superpowers/specs/2026-09-13-postgres-to-docker-design.md`.

| | |
|---|---|
| Databases | `ct_config` (all configuration), `ct_data` (accumulator values, entity state, Postgres-targeted feed tables) |
| Role | `csnx`, password = `DB_PASSWORD` from `.env` (same value the services use) |
| Superuser | `postgres`, password = `PG_SUPERUSER_PASSWORD` from `.env` (entrypoint only) |
| Host access | `localhost:5432` (bound to 127.0.0.1) for psql, GUIs, Alembic |

## Layout

```
postgres/
  init/01_roles_databases.sh   first boot: role + databases
  init/02_restore.sh           first boot: psql -f /seed/<db>.sql for each database
  seed/ct_config.sql               committed dump of ct_config (schema + data; connections table empty)
  seed/ct_config_connections.sql   GITIGNORED: connections rows -- Fernet-encrypted credentials
  seed/ct_data.sql                 committed dump of ct_data (accumulator_values, entities only)
  seed/manifest.txt                row counts at dump time, for scripts/pg_verify.py
```

`ct_config_connections.sql` exists only where `scripts/pg_dump_cloud.sh` has been run. Without it
the `connections` table starts empty and `app_settings` rows that reference connection ids point
at nothing until the connections are re-created in the UI (named-connections feature).

`init/` runs **only when the data volume is empty**. Re-running `docker compose up`
never re-seeds.

## Regenerate the seeds from Cloud SQL

```bash
scripts/pg_dump_cloud.sh        # needs the service-account JSON at the repo root; ~1 minute
```

Uses two throwaway containers (Cloud SQL Auth Proxy + `pg_dump` 18); nothing to install.
`ct_data` is dumped without the eleven stale batch-target tables and the `dashboards`
schema (decisions D2/D3 in the spec).

## Reset and re-seed the container

```bash
docker compose stop ct-api ct-batch ct-accumulator ct-entity
docker compose rm -sf postgres
docker volume rm control-tower-poc_pgdata
docker compose up -d postgres            # runs init/ again against the current seed/
scripts/pg_verify.py                     # counts vs manifest, sequences past max ids
docker compose up -d
```

## Backups

`scripts/pg_backup.sh` writes `backups/<UTC timestamp>/{ct_config,ct_data}.dump`
(custom format) and keeps the last 14. Restore one with
`docker compose exec -T postgres pg_restore -U csnx -d ct_config --clean --if-exists < backups/<ts>/ct_config.dump`.

## Azure later

Same connection path: set `PG_HOST` to the Azure host, `PG_SSLMODE=require`, and load the
two seed files with `psql -f`. Both are plain SQL and load into any supported major version.
