# Postgres to Docker Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Phase 0 is a set of decisions for the owner; Phases 1–3 are safe to run at any time (no behaviour change until Phase 4); Phase 4 is the cutover and needs a ~10 minute UI/API freeze.

**Goal:** Move `ct_config` and `ct_data` off Cloud SQL (`csnx-test:us-central1:prodbox`, Postgres 18.1) into a `postgres:18-alpine` container in the compose stack, seeded from whole-database dumps of the current data, with every service gaining a plain `PG_HOST` connection path that the later Azure move reuses unchanged.

**Architecture:** One container, two databases, role `csnx`. Seeds produced by a containerised proxy + `pg_dump` (no host tooling). First-boot init scripts create role/databases and restore. Services pick plain vs Cloud SQL Connector on `PG_HOST`; connector code stays until the Azure cleanup.

**Tech Stack:** Docker Compose, `postgres:18-alpine`, `gcr.io/cloud-sql-connectors/cloud-sql-proxy`, asyncpg + SQLAlchemy (ct-api), pg8000 (batch/accumulator/entity), bash (Git Bash on Windows), Python 3.12, pytest.

**Spec:** `docs/superpowers/specs/2026-09-13-postgres-to-docker-design.md`

---

## File Map

### New files

| File | Responsibility |
|---|---|
| `postgres/init/01_roles_databases.sh` | First boot: `csnx` role (password from `DB_PASSWORD`), `ct_config` + `ct_data` databases |
| `postgres/init/02_restore.sh` | First boot: restore `/seed/<db>.sql` per database, `ON_ERROR_STOP` |
| `postgres/seed/ct_config.sql` | Committed whole-database plain dump of `ct_config` (the `connections` table schema only) |
| `postgres/seed/ct_config_connections.sql` | **Gitignored** data-only dump of `connections` (Fernet-encrypted credentials); restored by init when present |
| `postgres/seed/ct_data.sql` | Committed plain dump of `ct_data` **without** the 11 stale batch-target tables or the `dashboards` schema (12 rows) |
| `postgres/seed/manifest.txt` | Row counts per table at dump time, both databases |
| `postgres/seed/.gitkeep`, `postgres/README.md` | Layout + how to regenerate / reset |
| `scripts/pg_dump_cloud.sh` | Containerised proxy + `pg_dump`: writes the three seed files |
| `scripts/pg_verify.py` | Compare local table counts + sequence positions against `manifest.txt` |
| `scripts/pg_backup.sh` | `pg_dump -Fc` both local databases into `backups/<date>/` |
| `ct_api/tests/test_settings_urls.py` | `database_url` / `ct_data_url` for both connection modes |
| `ct_batch/tests/test_db_params.py`, `ct_accumulator/tests/test_db_params.py`, `ct_entity/tests/test_db_params.py` | plain-connection parameter builder |

### Modified files

| File | Change |
|---|---|
| `ct_api/app/config.py` | `pg_host`, `pg_port`, `pg_sslmode`; `database_url`, `ct_data_url` properties |
| `ct_api/app/db.py` | plain engine when `pg_host` set, connector `async_creator` otherwise |
| `ct_api/app/api/routes/entities.py` | same for the `ct_data` engine |
| `ct_api/alembic/env.py`, `ct_api/alembic.ini` | env-driven URL (env.py already expects `settings.database_url`) |
| `ct_batch/config.py`, `ct_batch/db.py` | `PG_HOST` path via pg8000 |
| `ct_accumulator/config.py`, `ct_accumulator/db.py` | same |
| `ct_entity/config.py`, `ct_entity/db.py` | same |
| `ct_event_store/config.py`, `ct_event_store/sinks/postgres.py` | same (undeployed sink, kept consistent) |
| `docker-compose.yml` | `postgres` service; `PG_HOST` + `depends_on` on the four clients; remove `CLOUD_SQL_INSTANCE` + credential mounts from them |
| `.gitignore` | `backups/` |
| `.env` (not committed) | `PG_SUPERUSER_PASSWORD=...` |
| `CLAUDE.md`, `docs/docker-services.md`, `docs/architecture.md`, `README.md` | Postgres is a compose service; `localhost:5432` replaces the proxy on 5555 |

---

## Phase 0 — Decisions (owner)

- [x] **D1 `ct_reader`.** Something outside Control Tower has `SELECT` on 13 `ct_data` tables. *Decided: leave Cloud SQL `ct_data` in place for it; not recreated locally.*
- [x] **D2 stale batch-target tables** (`location`, `item_master`, `item_pack`, `item_vendor`, `trader`, `pick_slot`, `customer`, `employee`, `vendor`, `validvaldsc`, `section`; ~215 MB). *Decided: exclude — local `ct_data` is an alternative feed target, re-seeded by running feeds; the dump script excludes them.*
- [x] **D3 `dashboards` schema** in `ct_data` — not from this repo. *Decided: not migrated (`--exclude-schema`).*
- [x] **D4 `batch_feed_runs` history** (5,442 rows) in the committed `ct_config.sql`. *Decided: include.*
- [x] **D5 password.** *Decided: local `csnx` uses the current `DB_PASSWORD`; rotate after Cloud SQL retirement.*

---

## Phase 1 — Plain-connection path in every service (no behaviour change)

### Task 1: `ct_api` settings, engines, Alembic

**Files:** `ct_api/app/config.py`, `ct_api/app/db.py`, `ct_api/app/api/routes/entities.py`, `ct_api/alembic/env.py`, `ct_api/alembic.ini`, `ct_api/tests/test_settings_urls.py`

- [x] **Step 1: Settings.**
  ```python
  class Settings(BaseSettings):
      cloud_sql_instance: str = "csnx-test:us-central1:prodbox"
      db_name: str = "ct_config"
      db_data_name: str = "ct_data"
      db_user: str = "csnx"
      db_password: str = ""
      # Plain Postgres (Docker now, Azure later). When pg_host is set the Cloud SQL Connector is not used.
      pg_host: str | None = None
      pg_port: int = 5432
      pg_sslmode: str = "disable"       # "require" for Azure
      echo_sql: bool = False

      @property
      def uses_plain_postgres(self) -> bool:
          return bool(self.pg_host)

      def _url(self, db: str) -> str:
          from urllib.parse import quote_plus
          return (f"postgresql+asyncpg://{quote_plus(self.db_user)}:{quote_plus(self.db_password)}"
                  f"@{self.pg_host}:{self.pg_port}/{db}?ssl={self.pg_sslmode}")

      @property
      def database_url(self) -> str: return self._url(self.db_name)
      @property
      def ct_data_url(self) -> str: return self._url(self.db_data_name)
  ```
  asyncpg's SQLAlchemy dialect takes `ssl=disable|require|...` as the query parameter (not `sslmode`). `quote_plus` matters: the current password contains `>` `,` `%`.
- [x] **Step 2: `db.py`.**
  ```python
  if settings.uses_plain_postgres:
      engine = create_async_engine(settings.database_url, echo=settings.echo_sql, pool_pre_ping=True)
  else:
      engine = create_async_engine("postgresql+asyncpg://", async_creator=_get_conn, echo=settings.echo_sql)
  ```
  `close_connector()` becomes a no-op when the connector was never created (it already guards on `None`).
- [x] **Step 3: `entities.py`** `_get_ct_data_engine()`: same branch using `settings.ct_data_url`; keep the connector branch.
- [x] **Step 4: Alembic.** `env.py` line 13 already calls `settings.database_url` — it now exists. In `alembic.ini` leave `sqlalchemy.url` as the placeholder (env.py overrides it). Document: `cd ct_api && PG_HOST=localhost DB_PASSWORD=... alembic current`.
- [x] **Step 5: Tests** (`ct_api/tests/`, pytest, set env via `monkeypatch`): with `PG_HOST` → `database_url` starts `postgresql+asyncpg://csnx:` and ends `/ct_config?ssl=disable`, password percent-encoded; `ct_data_url` ends `/ct_data?ssl=disable`; without `PG_HOST` → `uses_plain_postgres` is False.
- [x] **Verify:** `docker compose up -d --build ct-api` with **no** `PG_HOST` → still healthy against Cloud SQL (behaviour unchanged).

### Task 2: pg8000 services

**Files:** `ct_batch/{config.py,db.py}`, `ct_accumulator/{config.py,db.py}`, `ct_entity/{config.py,db.py}`, `ct_event_store/{config.py,sinks/postgres.py}`, one `tests/test_db_params.py` per service

- [x] **Step 1: Config** — each `Config` dataclass gains
  ```python
  pg_host: str = field(default_factory=lambda: os.getenv("PG_HOST", ""))
  pg_port: int = field(default_factory=lambda: int(os.getenv("PG_PORT", "5432")))
  pg_sslmode: str = field(default_factory=lambda: os.getenv("PG_SSLMODE", "disable"))
  ```
- [x] **Step 2: `db.py`** — a pure helper plus the branch:
  ```python
  def plain_connect_kwargs(config, database: str) -> dict:
      kw = {"host": config.pg_host, "port": config.pg_port, "user": config.db_user,
            "password": config.db_password, "database": database}
      if config.pg_sslmode != "disable":
          import ssl
          kw["ssl_context"] = ssl.create_default_context()
      return kw

  def get_connection(config):           # (get_config_connection / get_data_connection in ct_batch)
      if config.pg_host:
          import pg8000.dbapi
          return pg8000.dbapi.connect(**plain_connect_kwargs(config, config.db_name))
      ...existing connector path unchanged...
  ```
  `pg8000.dbapi.connect` is what the Cloud SQL Connector hands back today, so cursors/commit semantics in the callers do not change.
- [x] **Step 3: Tests** — `plain_connect_kwargs` with `disable` has no `ssl_context`; with `require` it does; `ct_batch` variants pick `db_config_name` vs `db_data_name`.
- [x] **Verify:** rebuild the four images with no `PG_HOST` → containers behave as before; `python -m pytest` per service (in-image for `ct_batch`, as in the CDC work).

---

## Phase 2 — Container, init, seed and verify tooling (not yet switched)

### Task 3: `postgres` compose service and init scripts

**Files:** `docker-compose.yml`, `postgres/init/01_roles_databases.sh`, `postgres/init/02_restore.sh`, `postgres/README.md`, `.gitignore`, `.env`

- [x] **Step 1: compose service** (added, not yet referenced by others):
  ```yaml
  postgres:
    image: postgres:18-alpine
    environment:
      POSTGRES_USER: postgres
      POSTGRES_PASSWORD: ${PG_SUPERUSER_PASSWORD}
      POSTGRES_DB: postgres
      DB_PASSWORD: ${DB_PASSWORD}          # read by init/01 to create role csnx
    volumes:
      - pgdata:/var/lib/postgresql          # 18+ images: mount the parent, data lives in 18/docker beneath it
      - ./postgres/init:/docker-entrypoint-initdb.d:ro
      - ./postgres/seed:/seed:ro
    ports:
      - "127.0.0.1:5432:5432"
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres -d ct_config"]
      interval: 5s
      timeout: 3s
      retries: 20
      start_period: 30s
    restart: unless-stopped
  ```
  and `pgdata:` under `volumes:`. `pg_isready -d ct_config` keeps the service unhealthy until the databases exist, so dependants wait for the restore.
- [x] **Step 2: `01_roles_databases.sh`**
  ```bash
  #!/bin/bash
  set -euo pipefail
  psql -v ON_ERROR_STOP=1 -U postgres <<-SQL
      CREATE ROLE csnx LOGIN PASSWORD '${DB_PASSWORD}';
      CREATE DATABASE ct_config OWNER csnx;
      CREATE DATABASE ct_data   OWNER csnx;
  SQL
  ```
- [x] **Step 3: `02_restore.sh`**
  ```bash
  #!/bin/bash
  set -euo pipefail
  for db in ct_config ct_data; do
    if [ -f "/seed/$db.sql" ]; then
      echo "restoring /seed/$db.sql into $db"
      psql -v ON_ERROR_STOP=1 -U csnx -d "$db" -q -f "/seed/$db.sql"
    else
      echo "no seed for $db (empty database)"
    fi
  done
  ```
  Line endings must be LF (`.gitattributes`: `postgres/init/*.sh text eol=lf`) or the entrypoint fails with `^M`.
- [x] **Step 4:** `.gitignore` += `postgres/seed/*.dump`, `backups/`. `.env` += `PG_SUPERUSER_PASSWORD=<new>`. `postgres/README.md`: layout, regenerate, reset (`docker compose down postgres && docker volume rm control-tower-poc_pgdata`).
- [x] **Verify:** `docker compose config -q`; `docker compose up -d postgres` with an empty `postgres/seed/` → logs show role + two databases created, `no seed for ...`, healthy. Then `docker compose down postgres && docker volume rm control-tower-poc_pgdata`.

### Task 4: `scripts/pg_dump_cloud.sh`

- [x] **Step 1:** Script (bash; Windows: run from Git Bash with `MSYS_NO_PATHCONV=1`):
  ```bash
  #!/usr/bin/env bash
  # Dump ct_config (plain SQL) and ct_data (custom) from Cloud SQL using only containers.
  set -euo pipefail
  ROOT="$(cd "$(dirname "$0")/.." && pwd)"; SEED="$ROOT/postgres/seed"; mkdir -p "$SEED"
  source "$ROOT/.env"
  INSTANCE="${CLOUD_SQL_INSTANCE:-csnx-test:us-central1:prodbox}"
  # D2/D3: stale Postgres copies of feeds that now target ClickHouse, and a schema that is not this repo's
  EXCLUDE_TABLES="public.location public.item_master public.item_pack public.item_vendor public.trader public.pick_slot public.customer public.employee public.vendor public.validvaldsc public.section"
  EXCLUDE_SCHEMAS="dashboards"
  NET=ctpgdump-$$
  docker network create "$NET" >/dev/null
  trap 'docker rm -f ctpgproxy >/dev/null 2>&1 || true; docker network rm "$NET" >/dev/null 2>&1 || true' EXIT
  docker run -d --name ctpgproxy --network "$NET" \
    -v "$ROOT/csnx-test-42670ac109b3.json:/creds.json:ro" \
    gcr.io/cloud-sql-connectors/cloud-sql-proxy:2.14.0 \
    --credentials-file /creds.json --address 0.0.0.0 --port 5432 "$INSTANCE" >/dev/null
  sleep 5
  PG="docker run --rm --network $NET -e PGPASSWORD=$DB_PASSWORD -v $SEED:/out postgres:18-alpine"
  echo "dumping ct_config (plain SQL)..."
  $PG pg_dump -h ctpgproxy -U csnx -d ct_config --no-owner --no-privileges --encoding=UTF8 -f /out/ct_config.sql
  EXC=""; for t in $EXCLUDE_TABLES; do EXC="$EXC --exclude-table=$t"; done
  for sc in $EXCLUDE_SCHEMAS; do EXC="$EXC --exclude-schema=$sc"; done
  echo "dumping ct_data (plain SQL, without stale batch tables and dashboards)..."
  $PG pg_dump -h ctpgproxy -U csnx -d ct_data --no-owner --no-privileges --encoding=UTF8 $EXC -f /out/ct_data.sql
  echo "writing manifest..."
  for db in ct_config ct_data; do
    $PG psql -h ctpgproxy -U csnx -d "$db" -At -c \
      "SELECT '$db', n.nspname||'.'||c.relname, (xpath('/row/c/text()', query_to_xml('SELECT count(*) AS c FROM '||quote_ident(n.nspname)||'.'||quote_ident(c.relname), false, true, '')))[1]::text::bigint
       FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.relkind='r' AND n.nspname NOT IN ('pg_catalog','information_schema') ORDER BY 2"
  done > "$SEED/manifest.txt"
  echo "dumped at $(date -u +%FT%TZ)" >> "$SEED/manifest.txt"
  ls -la "$SEED"
  ```
  The `query_to_xml` trick yields exact counts for every table in one statement; `manifest.txt` lines are `db|schema.table|count`.
- [x] **Verify:** run it. Expect `ct_config.sql` a few MB, `ct_data.sql` a few KB (2 tables), `manifest.txt` with 23 + 19 lines (the manifest counts everything on Cloud SQL; verify compares only tables present locally and lists excluded ones as skipped).

### Task 5: `scripts/pg_verify.py` and `scripts/pg_backup.sh`

- [x] **Step 1: `pg_verify.py`** — reads `postgres/seed/manifest.txt`, connects to `localhost:5432` as `csnx` (`DB_PASSWORD` from `.env`, `pg8000` or `psycopg` from a venv, or run it inside the `postgres` container with `psql` — choose `docker compose exec postgres psql` so no host Python deps are needed: the script is then bash producing the same `db|table|count` lines and `diff`ing against the manifest). Also assert each sequence's `last_value >= max(id)` of its table. Exit non-zero on any difference.
- [x] **Step 2: `pg_backup.sh`** — `docker compose exec -T postgres pg_dump -U csnx -Fc ct_config > backups/<date>/ct_config.dump` and same for `ct_data`; prune to the last 14. Note for Task Scheduler.
- [x] **Verify:** Task 6 uses both.

---

## Phase 3 — Rehearsal (Cloud SQL still live)

### Task 6: restore for real, verify, exercise the API against it

- [x] **Step 1:** `scripts/pg_dump_cloud.sh` (fresh dump).
- [x] **Step 2:** `docker compose up -d postgres`; watch `docker compose logs -f postgres` through both restores to `ready to accept connections`.
- [x] **Step 3:** `scripts/pg_verify.sh` → zero differences; sequences past max ids.
- [x] **Step 4:** one API container against the local database without touching the running one:
  `docker compose run --rm --no-deps -e PG_HOST=postgres -p 8011:8001 ct-api` then `curl localhost:8011/api/v1/batch-feeds | jq length` → 123; `GET /api/v1/cdc-mappings` → 5; `GET /api/v1/boards` → 3. Stop it.
- [x] **Step 5:** `docker compose down postgres && docker volume rm control-tower-poc_pgdata` (the cutover re-seeds from a dump taken *after* the freeze so nothing written in between is lost).

---

## Phase 4 — Cutover

### Task 7: switch compose to the container

**Files:** `docker-compose.yml`

- [x] **Step 1:** For `ct-api`, `ct-batch`, `ct-accumulator`, `ct-entity`: add `PG_HOST: postgres` (and `PG_PORT`, `PG_SSLMODE` defaults are fine); add `postgres: condition: service_healthy` to `depends_on`; remove `CLOUD_SQL_INSTANCE`, `GOOGLE_APPLICATION_CREDENTIALS` and the `csnx-test-*.json` volume line. Keep `DB_*` variables. Do **not** `up` yet.
- [x] **Step 2:** `docker compose config -q`.

### Task 8: runbook

- [x] **Step 1 — freeze (T+0):** `docker compose stop ct-api ct-config ct-ui ct-batch ct-accumulator ct-entity`. Confirm `pg_stat_activity` on Cloud SQL shows no `csnx` sessions (the inventory script in the spec, minus the counts).
- [x] **Step 2 — dump (T+1):** `scripts/pg_dump_cloud.sh`.
- [x] **Step 3 — start (T+4):** `docker compose up -d postgres`; wait healthy.
- [x] **Step 4 — verify (T+6):** `scripts/pg_verify.sh` → clean, or stop and roll back.
- [x] **Step 5 — switch (T+7):** `docker compose up -d`. Checks, in order: `curl localhost:8001/health`; `GET /api/v1/batch-feeds` → 123; `docker compose logs ct-batch | grep Scheduled | wc -l` → 121; `cdc-service` next refresh logs `Loaded 5 active CDC mappings` and `2 enabled cdc replica feeds`; both writers `Loaded 2 enabled cdc feeds`; Config UI on :5173 lists feeds; `ct-ui` on :5174 shows 3 boards; `SELECT count(*) FROM accumulator_values` locally grows on the next business event.
- [x] **Step 6 — commit (T+10):** seeds (`ct_config.sql`, `ct_data.sql`, `manifest.txt`), compose, docs.
- [x] **Rollback at any step:** `git checkout -- docker-compose.yml && docker compose up -d`.

### Task 9: docs

**Files:** `CLAUDE.md`, `docs/docker-services.md`, `docs/architecture.md`, `README.md`

- [x] `CLAUDE.md`: Postgres section → compose service `postgres`, `localhost:5432` for psql/GUIs/Alembic, `postgres/seed/` regenerate/reset, Cloud SQL "retained read-only pending Azure"; remove the proxy instructions; prerequisites lose the service-account JSON (still needed only for `scripts/pg_dump_cloud.sh`).
- [x] `docs/docker-services.md`: `postgres` service section; env table for the four clients.
- [x] `docs/architecture.md`, `README.md`: diagram boxes.

---

## Phase 5 — After cutover

- [x] **Alembic baseline:** `cd ct_api && PG_HOST=localhost DB_PASSWORD=... .venv/Scripts/alembic stamp 002`; from now on schema changes are migrations, and the lifespan `ALTER`s in `main.py` can be retired in a follow-up.
- [x] **Backups:** first `scripts/pg_backup.sh`; schedule daily (Task Scheduler) while this is the only copy.
- [ ] **Cloud SQL:** leave as is; note the date; decide with D1/D3 owners when it can go.
- [ ] **Azure prep (separate plan):** confirm Flexible Server supports Postgres 18 at that date (both seeds are already plain SQL); `PG_HOST=<azure-host> PG_SSLMODE=require`; remove connector deps, `GOOGLE_APPLICATION_CREDENTIALS` and JSON mounts from all five services and the compose file.

---

## Cutover record (2026-09-13)

Freeze 18:50:54Z -> ct-api healthy on the container 18:51:37Z: **~45 s** of API/UI downtime (budget was 10 min). Fresh dump, `VERIFY PASS` (25 tables count-matched, 17 skipped as excluded, sequences past max ids), then all checks green: 123 feeds, 3 cdc feeds, 5 mappings, 3 boards, both UIs 200, `ct-batch` scheduling, 0 Cloud SQL connector references in `ct-api` logs, live `csnx` sessions on local `ct_config` and `ct_data`. Alembic stamped at `002`; first `scripts/pg_backup.sh` taken.

Rehearsal findings folded in before the cutover: `postgres:18` images mount the data volume at `/var/lib/postgresql` (not `.../data`); `.env` must not be `source`d (password contains `>`/`,`); the `connections` table's Fernet-encrypted credentials are kept out of git in a separate seed file.
