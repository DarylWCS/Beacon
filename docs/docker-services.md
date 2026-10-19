# Control Tower -- Docker Services Guide

This document describes each container in the Docker Compose stack, its role in the business event pipeline, and how to configure it.

## Data Flow Overview

```
DB2 (CLICKS)                          Host Services
  ASN Capture                          ┌─────────────────┐
  CD Tables (CSNX_CDC)                 │  Config API      │
       │                               │  (ct_api :8001)  │
       │ SQL polling                   └────────┬─────────┘
       │                                        │ GET /api/v1/cdc-mappings
       ▼                                        │
┌──────────────────────────────────────────────▼──────────┐
│                     cdc-service                          │
│                                                          │
│  1. Polls CD tables for new changes                     │
│  2. Looks up CDC mappings (with trigger conditions)     │
│  3. Evaluates triggers: what changed? from→to?          │
│  4. Applies field mappings, transforms, lookups         │
│  5. Publishes business events to Redis Stream           │
│                                                          │
└──────────────────────────┬───────────────────────────────┘
                           │ business events
                           ▼
                    ┌──────────────┐
                    │    redis     │
                    │              │
                    │  ct.events   │
                    │  stream      │
                    └──────┬───────┘
                           │
              ┌────────────┼────────────┐
              ▼            ▼            ▼
        Pipeline      Other         Monitoring
        Worker       Systems       Scripts
       (ct_consume)  (interfaces)
```

---

## Services

### 1. redis

**Role:** Message broker and stream store. Hosts the `ct.events` Redis Stream containing business events consumed by the pipeline worker and any other downstream systems.

| Setting | Value |
|---------|-------|
| Image | `redis:7-alpine` |
| Port | `6379` |
| Persistence | AOF (append-only file) via `--appendonly yes` |
| Volume | `redis-data` (persists across restarts) |
| Health check | `redis-cli ping` |

**Useful Commands:**

```bash
# Check stream length
docker compose exec redis redis-cli XLEN ct.events

# Read last 5 business events
docker compose exec redis redis-cli XREVRANGE ct.events + - COUNT 5

# Monitor all commands in real time
docker compose exec redis redis-cli MONITOR
```

---

### 2. cdc-service

**Role:** The core pipeline service. Polls DB2 SQL Replication CD tables for changes, evaluates trigger conditions and CDC mapping rules, enriches with DB2 lookups, and publishes business events directly to the `ct.events` Redis Stream.

This is a single service that combines CDC polling, event mapping, and enrichment -- there are no intermediate raw event streams.

| Setting | Value |
|---------|-------|
| Build context | `ct_csnx/Dockerfile` |
| Entrypoint | `python service.py` |
| Depends on | `redis` (healthy) |
| Source code | `ct_csnx/service.py`, `ct_csnx/transformer.py`, `ct_csnx/mapping_loader.py`, `ct_csnx/lookup_executor.py` |

**How It Works:**

1. Connects to DB2 with isolation level `UR` (uncommitted read) to avoid lock contention.
2. Queries `ASN.IBMSNAP_REGISTER` to discover the CD table for each wanted source table. The wanted set is the union of `CDC_SOURCE_TABLES`, every table an active CDC mapping references, and every enabled batch feed with `load_mode=cdc`; it is re-reconciled every `MAPPING_REFRESH_INTERVAL_S` seconds, so a new feed is picked up without a restart.
3. Resumes each table's offset from the Redis hash `ct.cdc.offsets`; a table with no stored offset starts at its latest `IBMSNAP_COMMITSEQ` so only new changes are captured.
4. Fetches active CDC mappings and cdc feeds from the Config API (refreshes every `MAPPING_REFRESH_INTERVAL_S` seconds).
5. Polls each CD table every `CDC_POLL_INTERVAL_S` seconds in bounded batches (`REPLICA_BATCH_ROWS`) that never end mid-commit. For each new row:
   - Builds before/after images from the CD table's `X`-prefixed and regular columns.
   - Looks up matching CDC mappings by (schema, table, operation).
   - **Evaluates trigger conditions** -- checks if the specified field changed to/from the expected values.
   - Applies change_columns filter, row filter, field mappings, computed fields, and DB2 lookups.
   - Collects the resulting business events for `ct.events`.
   - If the table is a cdc replica feed, also builds a replica message (source column names, op, commit/intent sequence as hex, capture time) for `ct.replica`.
6. Publishes the batch's events, then its replica rows, then writes the offset. A crash before the offset write re-polls the batch: delivery is at-least-once and every downstream sink is idempotent (`event_id` is a uuid5 of the CD row; the replica writers use insert-deduplication tokens).
7. Writes per-table status (last offset, last poll, rows, error) to the Redis hash `ct.cdc.status`.

**Environment Variables:**

| Variable | Description | Example |
|----------|-------------|---------|
| `DB2_DSN` | IBM DB2 connection string | `DATABASE=CLICKS;HOSTNAME=34.60.17.146;PORT=50000;...` |
| `REDIS_URL` | Redis connection URL | `redis://redis:6379` |
| `OUTPUT_STREAM` | Redis Stream for business events | `ct.events` |
| `CT_API_URL` | Config API base URL | `http://host.docker.internal:8001/api/v1` |
| `CDC_CONTROL_SCHEMA` | DB2 schema for ASN control tables | `ASN` |
| `CDC_SOURCE_TABLES` | Comma-separated `SCHEMA.TABLE` list | `CSNX.SCWT_TASK,...` |
| `CDC_POLL_INTERVAL_S` | Seconds between polling cycles | `1.0` |
| `MAPPING_REFRESH_INTERVAL_S` | Seconds between mapping / feed reloads and table reconcile | `30` |
| `REPLICA_STREAM` | Redis Stream for replica rows (cdc feeds) | `ct.replica` |
| `REPLICA_BATCH_ROWS` | Max CD rows fetched per table per poll (trimmed to a commit boundary) | `5000` |
| `REPLICA_STREAM_MAXLEN` | Approximate `MAXLEN` applied on `XADD` to `ct.replica`. Same value on `ct-csv-feed`. Consumed entries stay until this trims them, about 1.7 KB each: 5,000,000 reached 8.4 GB and Redis was OOM-killed on 2026-10-07 | `1000000` |
| `OFFSETS_KEY` | Redis hash holding per-CD-table offsets | `ct.cdc.offsets` |
| `STATUS_KEY` | Redis hash holding per-CD-table poll status | `ct.cdc.status` |

**Business Event Format:**

```json
{
  "event_type": "task_completed",
  "event_id": "a1b2c3d4-...",
  "timestamp": "2026-04-11T13:24:55Z",
  "source": "csnx.scwt_task",
  "data": {
    "task_id": 110249212,
    "employee_code": "DJF",
    "complete_date": "2026-04-11",
    "pallet_qty": 10
  }
}
```

**Trigger Conditions:**

Each CDC mapping can optionally define a trigger condition:
- `trigger_field` -- the DB2 column to watch
- `trigger_from` -- the before value (null = any)
- `trigger_to` -- the after value (null = any)

Example: SCWT_TASK with `trigger_field=TASK_STATUS, trigger_to=C` only fires when TASK_STATUS changes **to** `C` (completed).

Multiple mappings per table with different triggers allow different business events from the same table:

| trigger_field | trigger_to | Event Type |
|---|---|---|
| TASK_STATUS | R | `task_ready` |
| TASK_STATUS | A | `task_assigned` |
| TASK_STATUS | S | `task_started` |
| TASK_STATUS | C | `task_completed` |

---

### 3. ct-replica-raw / ct-replica-current

**Role:** Land replica rows from `ct.replica` in ClickHouse. One image (`ct_replica_writer/`), two deployments that differ only in `SINK_MODE` and consumer group:

| Service | `SINK_MODE` | Group | Writes | Engine |
|---|---|---|---|---|
| `ct-replica-raw` | `raw` | `replica-raw` | `<db>.<table>_raw` + view `vh_<table>` (only feeds with `keep_history`) | `MergeTree`, partitioned by month of `_commit_ts`, optional TTL from `retention_months` |
| `ct-replica-current` | `current` | `replica-current` | `<db>.<table>_current` + view `v_<table>` (every cdc feed) | `ReplacingMergeTree(_commitseq, is_deleted)`, one row per key, deletes dropped by `FINAL` |

`<db>` is the feed's `target_schema` -- `ct_master` for every cdc feed since the 2026-09-15 consolidation -- and `<table>` its `target_table`. Column types come from the feed's column mappings (same DB2/Postgres -> ClickHouse type map as the batch sink); key columns are never `Nullable`.

Both tables carry the same plumbing columns: `tenant_id` (always 1 today, and the first column of the sorting key), `_commitseq`, `_commit_ts` (when DB2 committed, from the `IBMSNAP_UOW` join), `_captured_at` (when the poller read the CD row), plus `_op`/`_intentseq`/`_ingested_at` on `_raw` and `is_deleted` on `_current`. `_raw` partitions and expires by `_commit_ts`, so a catch-up after an outage lands in the months the changes actually happened; `_captured_at - _commit_ts` is the capture lag.

**How It Works:**

1. On start, drains its own pending entries (`XREADGROUP ... 0`) left by a previous run, flushing and acking them before reading anything new.
2. Reads `ct.replica`, decodes each entry and buffers it **per table**.
3. A table is flushed when it holds `TABLE_BATCH_ROWS`, or its oldest row is `FLUSH_INTERVAL_S` old, or the process holds `MAX_BUFFERED_ROWS` in total (largest tables first). Busy tables therefore get large inserts; quiet ones bounded latency.
4. Each insert is `JSONEachRow` with an `insert_deduplication_token` derived from the batch's Redis message ids, so a retry after a crash between insert and `XACK` is dropped by ClickHouse (`non_replicated_deduplication_window = 1000` on both tables). `ct-replica-current` also collapses multiple changes to one key within a batch to the latest `(commitseq, intentseq)`.
5. Acks only what was inserted. Unparseable entries and rows for unknown feeds go to `ct.replica._dlq` with a `reason`.
6. Refreshes cdc feeds from the Config API every `REFRESH_INTERVAL_S` seconds; new feeds get their database, table and view created (`CREATE ... IF NOT EXISTS`), and columns added to a mapping are `ALTER TABLE ADD COLUMN`ed.
7. Writes per-table status to the Redis hash `ct.replica.status.<mode>`.

**Environment Variables:**

| Variable | Description | Default |
|----------|-------------|---------|
| `SINK_MODE` | `raw` or `current` (required) | -- |
| `CONSUMER_GROUP` | Consumer group on `ct.replica` | `replica-<mode>` |
| `INPUT_STREAM` / `DLQ_STREAM` | Stream to consume / dead-letter stream | `ct.replica` / `ct.replica._dlq` |
| `TABLE_BATCH_ROWS` | Flush a table at this many rows | `20000` |
| `FLUSH_INTERVAL_S` | Flush a table when its oldest row is this old | `5` |
| `MAX_BUFFERED_ROWS` | Memory guard across all tables | `200000` |
| `READ_COUNT` / `BLOCK_MS` | `XREADGROUP` count / block | `2000` / `500` |
| `AUTOCLAIM_IDLE_MS` | Reclaim entries idle this long on other consumers | `300000` |
| `CT_API_URL` / `REFRESH_INTERVAL_S` | Config API and feed refresh cadence | -- / `30` |
| `TENANT_ID` | Stamped on every row's `tenant_id`. Must match `ct-batch`, which stamps the seed rows | `1` |
| `CLICKHOUSE_HOST/PORT/USER/PASSWORD/SECURE` | ClickHouse connection (no database: created per feed) | -- |

**Seeding a new replica feed:** create the feed with `load_mode = cdc` in the Config UI, enable it, wait for both writers to log that the tables exist, then click **Seed Now** on the feed's edit page. The seed (run by `ct-batch`) loads the table's current rows at version 0; any change captured by CDC outranks them, so the order is safe in every interleaving.

**Health:** `python scripts/replica_lag.py` prints stream length, per-group lag, offsets and both status hashes.

**Moving a feed between ClickHouse databases:** change `target_schema` and the writers create the table and views in the new database, but the old ones stay behind and keep their rows. `scripts/move_replicas_to_ct_master.py` does the move properly -- stop the writers, `RENAME TABLE` across databases (metadata-only: both are Atomic, so parts are never rewritten), drop the stale views, repoint the feeds, start the writers, which rebuild the views. A view cannot be renamed: its body hardcodes the source database.

**Rebuilding after a shape change:** a change to the sorting key, the engine arguments or the partition key cannot be `ALTER`ed in, so the tables have to be dropped and reseeded. `scripts/rebuild_replica_tables.py` does it in steps -- `plan` (what would be lost), `drop --yes`, restart the writers so they re-create, `wait`, `seed`, `verify`. A missing plumbing column alone is handled without a rebuild: `ensure()` `ALTER`s it in and logs a warning that the table's key and engine are still the old ones.

---

### 3b. ct-csv-feed

Turns the customer's daily CSV snapshots in `data/csv/` into `ct.replica` changes, so they
land in the same `<t>_raw` / `<t>_current` tables as the DB2 CDC feeds. Each drop is sorted
by primary key, merge-joined against the previous snapshot (the baseline), and only the
inserts, updates and deletes are published. The first load of a table is Seed Now
(`ct-batch`), never this service. Design: `docs/superpowers/specs/2026-09-29-csv-snapshot-feeds-design.md`
and, for the worker pool, `2026-10-06-csv-feed-parallel-design.md`.

| Setting | Default | Meaning |
|---|---|---|
| `CSV_WORKERS` | `3` | feeds processed at once, each in its own process, largest drop first |
| `CSV_WORK_DIR` | `/work` | sort chunks, staging and merged files; the `ct-csv-work` volume, emptied at startup |
| `CSV_STATE_DIR` | `/data/csv/.state` | baselines only, on the bind mount; must survive restarts |
| `SORT_CHUNK_ROWS` | `200000` | rows sorted in memory at a time, per worker |
| `REPLICA_STREAM_MAXLEN` | `1000000` | the stream cap; must match `cdc-service`'s, and stay above the high-water mark |
| `CSV_STREAM_HIGH_WATER` | `500000` | publishing pauses while the replica writers' unread backlog is above this |

- **Disk.** `/work` peaks at about `CSV_WORKERS` x 3 x the JSON size of the largest tables in
  flight: 24 GB worst case. It is on Docker Desktop's virtual disk; give that at least 64 GB.
- **Memory.** About 1-1.5 GB per worker; `mem_limit: 6g`. Docker Desktop needs at least 8 GB.
  If the container is OOM-killed, lower `CSV_WORKERS` or `SORT_CHUNK_ROWS`.
- **After a restart** the service empties `/work` and clears staging, merged, `.tmp` and
  `tmp*` leftovers from `.state`; it never touches a baseline.
- **Status.** `HGETALL ct.csv.status` shows each feed's last action: `running` while it is in
  progress, then `publish`, `adopt`, `interrupted` or `error`.
- **Commands.** `docker compose exec ct-csv-feed python service.py run-once [FEED]` or
  `adopt [FEED]` run through the same worker pool. Both exit 1 if any feed failed.

### 4. postgres

**Role:** PostgreSQL 18 for `ct_config` (all configuration) and `ct_data` (Postgres-targeted batch feed tables). Replaced Cloud SQL on 2026-09-13; design in `docs/superpowers/specs/2026-09-13-postgres-to-docker-design.md`.

| Setting | Value |
|---------|-------|
| Image | `postgres:18-alpine` |
| Volume | `pgdata` mounted at `/var/lib/postgresql` (18+ image layout) |
| Port | `127.0.0.1:5441` (host tools only; services use the compose network) |
| Role | `csnx` / `DB_PASSWORD`; superuser `postgres` / `PG_SUPERUSER_PASSWORD` |
| First boot | `postgres/init/*.sh`: create role + databases, restore `postgres/seed/*.sql` (`ON_ERROR_STOP`) |
| Health | `pg_isready -d ct_config` -- unhealthy until the restore has finished, so dependants wait |

Clients (`ct-api`, `ct-batch`) set `PG_HOST: postgres`; with `PG_HOST` unset they fall back to the Cloud SQL Connector (rollback path, removed at the Azure move). Refresh the committed seeds from the running container with `scripts/pg_dump_local.sh` (`scripts/pg_dump_cloud.sh` is the historical Cloud SQL export), check a restore with `scripts/pg_verify.py`, back up with `scripts/pg_backup.sh`. Details: `postgres/README.md`.

`ct-accumulator` and `ct-entity` were retired on 2026-09-13 (their tables were never read); entity lifecycles are views in `clickhouse/views/` (`scripts/ch_apply_views.sh`).

Measures are ClickHouse views (`ct_reporting.kv_<id>`) that `ct-api` builds when a measure is saved, as the `ct_metric_builder` user; measures a metric uses are pre-aggregated into the `ct_metric` database by refreshable materialized views. `ct-api` reads these settings for it: `CLICKHOUSE_BUILDER_USER` / `CLICKHOUSE_BUILDER_PASSWORD`, `CT_REPORTING_DB`, `CT_METRIC_DB`, `CT_TENANT_TZ` (bucket time zone; zones with daylight saving are refused) and `TENANT_ID` (stamped on pre-aggregated rows; must match the replica writers). Create the user and database on a fresh ClickHouse volume with `scripts/ch_apply_access.sh`. After a ClickHouse restart every pre-aggregated measure refreshes at once (no Keeper coordination on the Docker stack), so expect a few minutes of load and stale tiles.

### 5. ct-odata and ct-api-proxy

**Role:** the OData v4 feed Power BI and Excel open with their built-in connector
(`ct-odata`), and the external APIs' own HTTPS endpoint (`ct-api-proxy`, Caddy), separate
from Beacon. Design: `docs/superpowers/specs/2026-10-19-control-tower-odata-api-design.md`.

| Setting | Value |
|---------|-------|
| ct-odata | built from `ct_odata/`, `127.0.0.1:8004` (outside callers come through the proxy) |
| ct-api-proxy | `caddy:2.8.4-alpine`, ports 443 / 80; `/odata/v1` → ct-odata, `/v1` → ct-query, else 404 |
| Data connection | the **OData connection** (ct-config → Connections): `ct_odata_reader`, registered to one tenant; no fallback |
| Audit | `api_audit_log` through the query connection, like ct-query |
| `.env` | `API_PUBLIC_HOST`, `API_TLS` (`internal` / an e-mail for Let's Encrypt / `/certs/cert.pem /certs/key.pem`), `ODATA_PUBLIC_URL`, `ODATA_TOKEN_SECRET` |
| Health | `curl http://localhost:8004/healthz` (tenant, connections, entity sets, skipped tables) |
| Check now | `docker compose exec ct-odata python check.py` (nightly at 02:45 tenant time; Beacon alert `odata-catalog-check`) |

Which `rv_` / `dv_` views it serves, and on which date column, is set in ct-config → **OData
Views**; API client scopes (`odata:measures`, `odata:detail:*`, ...) in → **API Clients**.
Service details: `ct_odata/README.md`; proxy and certificates: `ct_api_proxy/README.md`;
Power BI templates: `ct_odata/powerbi/`.

---

## Host Services (Not Containerized)

### Config API (ct_api)

```bash
PG_HOST=localhost PG_PORT=5441 DB_PASSWORD=... cd ct_api && .venv/bin/uvicorn app.main:app --port 8001   # Postgres via localhost:5441
```

### Config UI (ct_config)

```bash
cd ct_config && npm run dev    # port 5178
```

### Pipeline Worker (ct_consume)

```bash
cd ct_consume && python main.py
```

---

## Startup Order

```bash
# 1. Start infrastructure + service
docker compose up -d --build

# 2. (optional) host-mode dev services (in separate terminals; stop the matching container first)
PG_HOST=localhost cd ct_api && .venv/bin/uvicorn app.main:app --port 8001
cd ct_config && npm run dev
cd ct_consume && python main.py
```

Dependency chain: `redis, postgres (healthy) → ct-api (healthy) → cdc-service, ct-batch, ct-writer, replica writers, UIs`

---

## Monitoring and Troubleshooting

```bash
# Container status
docker compose ps

# Service logs
docker compose logs -f cdc-service

# Watch business events
python scripts/consume_ct_events.py

# Inspect all Redis streams
python scripts/consume_cdc_raw.py

# Stream length
docker compose exec redis redis-cli XLEN ct.events
```

### Adding New Tables

1. Enable ASN capture on the DB2 table and verify the CD table exists in `CSNX_CDC`.
2. Add the table to `CDC_SOURCE_TABLES` in docker-compose and restart: `docker compose restart cdc-service`.
3. Create CDC Mapping(s) in the Config UI (`/cdc-mappings/new`) with appropriate trigger conditions.
4. The service picks up new mappings on its next refresh cycle.
