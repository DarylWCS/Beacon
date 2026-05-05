# Batch Feed Service — Design Sketch

Status: **draft / proposal** — not yet implemented.

A scheduled batch ETL service for reference/master data that does not belong on the Redis event stream. Sits alongside `ct_csnx` (live CDC) but is fully independent.

## Goals

- Scheduled extracts of large or rarely-changing data sets from DB2 into Postgres (`ct_data` or a new `ct_master` DB — TBD).
- Source-agnostic design: DB2 today, REST/S3/other DBs later, no rewrite.
- Configured through the existing Config UI/API pattern (table-driven, no code changes for a new feed).
- Portable across cloud platforms — no GCP-specific scheduling. APScheduler runs inside the service.
- Idempotent runs with full-refresh and incremental-watermark modes.

## Non-goals

- Streaming or near-real-time. The CDC pipeline already covers that.
- Complex DAGs, sensors, or cross-feed dependencies. If we ever need that, switch to Airflow/Dagster.
- Schema migration of target tables. Auto-create only; column adds/removes are explicit.

## Architecture fit

```
DB2  ──► ct_batch (Python, APScheduler)  ──►  Cloud SQL Postgres
              ▲
              │  reads feed config
              │
        ct-api  ──►  batch_feeds / batch_feed_columns / batch_feed_runs
              ▲
              │
        ct-config (UI screen: Batch Feeds)
```

New container in `docker-compose.yml`: `ct-batch`. Same image conventions as `ct_csnx`/`ct_event_store`/`ct_accumulator`.

---

## Database schema

Three tables, in the existing `ct_config` Postgres DB. Owned by Alembic.

### `batch_feeds`

| Column | Type | Notes |
|---|---|---|
| `id` | `serial PK` | |
| `name` | `text unique not null` | slug, e.g. `scwt_item_master` |
| `description` | `text` | |
| `source_type` | `text not null` | `'db2'` today; `'rest'`, `'s3'` later |
| `source_config` | `jsonb not null` | source-specific. For DB2: `{"schema":"CSNX","table":"SCWT_ITEM","where":"STATUS='A'"}`. Connection itself comes from env, not stored here. |
| `target_schema` | `text not null` | e.g. `public` or `master` |
| `target_table` | `text not null` | |
| `load_mode` | `text not null` | `'full_refresh'` \| `'incremental'` |
| `watermark_column` | `text` | required when `load_mode='incremental'` |
| `watermark_value` | `text` | last successful high-water mark; text so it works for ts/int/etc., cast at runtime |
| `primary_key_columns` | `text[]` | used for upsert in incremental mode and for table auto-create |
| `schedule_cron` | `text not null` | e.g. `'0 2 * * *'` — APScheduler reads this |
| `enabled` | `boolean not null default true` | |
| `batch_size` | `int not null default 5000` | rows per fetch from DB2 |
| `auto_create_target` | `boolean not null default true` | create target table from column metadata if missing |
| `created_at`, `updated_at` | `timestamptz` | |

**Constraints**
- `check (load_mode in ('full_refresh','incremental'))`
- `check (load_mode <> 'incremental' or watermark_column is not null)`

### `batch_feed_columns`

| Column | Type | Notes |
|---|---|---|
| `id` | `serial PK` | |
| `feed_id` | `int not null references batch_feeds on delete cascade` | |
| `source_column` | `text not null` | DB2 column name |
| `source_type` | `text` | optional, docs only |
| `target_column` | `text not null` | Postgres column name |
| `target_type` | `text not null` | Postgres type, e.g. `text`, `numeric(18,4)`, `timestamptz` — used for DDL when auto-creating |
| `transform` | `text` | optional expression, same shape as `cdc_mappings.field_mappings` transforms; null = passthrough |
| `nullable` | `boolean not null default true` | |
| `is_primary_key` | `boolean not null default false` | |
| `ordinal` | `int not null` | column order in target table |

**Constraints**
- `unique (feed_id, target_column)`
- `unique (feed_id, ordinal)`

### `batch_feed_runs`

| Column | Type | Notes |
|---|---|---|
| `id` | `bigserial PK` | |
| `feed_id` | `int not null references batch_feeds on delete cascade` | |
| `started_at` | `timestamptz not null default now()` | |
| `finished_at` | `timestamptz` | null while running |
| `status` | `text not null` | `'running'` \| `'success'` \| `'failed'` \| `'cancelled'` |
| `rows_read` | `bigint default 0` | |
| `rows_written` | `bigint default 0` | |
| `watermark_before` | `text` | |
| `watermark_after` | `text` | committed back to `batch_feeds.watermark_value` on success |
| `error_message` | `text` | |
| `triggered_by` | `text not null` | `'schedule'` \| `'manual'` \| `'api'` |

**Index:** `(feed_id, started_at desc)` — UI history view.

---

## Service layout (`ct_batch/`)

```
ct_batch/
├── Dockerfile
├── requirements.txt
├── pyproject.toml
└── ct_batch/
    ├── __init__.py
    ├── main.py                 # entrypoint: starts scheduler + HTTP control plane
    ├── config.py               # env: DB2 creds, Postgres conn, poll interval
    ├── scheduler.py            # APScheduler wiring; sync from batch_feeds → jobs
    ├── runner.py               # the run lifecycle (one feed, one execution)
    ├── repository.py           # async SQLAlchemy access to batch_feeds/columns/runs
    ├── ddl.py                  # auto-create target table from column metadata
    ├── transforms.py           # shared with ct_csnx if practical; same expr language
    ├── api.py                  # tiny FastAPI: /health, /feeds/{id}/run (manual trigger), /feeds/{id}/cancel
    └── sources/
        ├── __init__.py
        ├── base.py             # Source protocol (see below)
        └── db2.py              # ibm_db_dbi implementation
```

### `Source` protocol

```python
# sources/base.py
from typing import Protocol, Iterator

class Source(Protocol):
    def open(self) -> None: ...
    def close(self) -> None: ...

    def discover_columns(self, source_config: dict) -> list[dict]:
        """Return [{name, type, nullable}] — used for UI 'introspect table' button."""
        ...

    def fetch(
        self,
        source_config: dict,
        watermark_column: str | None,
        watermark_value: str | None,
        batch_size: int,
    ) -> Iterator[list[dict]]:
        """Yield batches of rows as list[dict] keyed by source column name.
        Driver decides server-side cursor / pagination strategy."""
        ...
```

`sources/db2.py` uses `ibm_db_dbi` (DB-API 2.0) with a server-side cursor and `fetchmany(batch_size)`. Future `sources/rest.py`, `sources/s3.py`, `sources/postgres.py` slot in alongside.

### Run lifecycle (`runner.py`)

```
1. Acquire pg advisory lock on hashtext('batch_feed:'||feed_id).
   - If already held → log + exit (overlapping run).
2. Insert batch_feed_runs row, status='running', triggered_by, watermark_before.
3. Resolve source via SOURCE_REGISTRY[feed.source_type].
4. If auto_create_target and target table missing: run CREATE TABLE from columns.
5. Open source; iterate fetch() in batches.
   - Apply transforms per column.
   - Track max(watermark_column) seen → watermark_after.
6. Write strategy:
   - full_refresh: COPY into {target}__stg; on completion, txn { truncate target; insert into target select * from stg; drop table stg; }.
   - incremental: INSERT ... ON CONFLICT (pk_cols) DO UPDATE batched per fetch.
7. On success: update batch_feeds.watermark_value, update run row (status='success', rows_*).
8. On error: rollback writes, update run row (status='failed', error_message).
9. Release advisory lock (always, even on crash — autoreleased on connection close).
```

### Scheduler (`scheduler.py`)

- One `BackgroundScheduler` (or `AsyncIOScheduler` if we go fully async).
- On startup, load all `enabled=true` feeds and add a `CronTrigger(schedule_cron)` per feed; job ID = `feed:{id}`.
- Every 30s, poll `batch_feeds` for changes (compare `updated_at` per feed):
  - new/changed → remove + re-add job
  - disabled → remove job
  - deleted → remove job
- Alternative: Postgres `LISTEN/NOTIFY` from a trigger on `batch_feeds`. Cleaner, but adds DB plumbing — start with the 30s poll.

### Manual trigger / control plane (`api.py`)

Tiny FastAPI app on a separate port (e.g. 8002):

- `GET /health` — liveness, scheduler status, count of registered jobs.
- `POST /feeds/{id}/run` — enqueue an immediate run (`triggered_by='manual'`). Returns run id.
- `POST /feeds/{id}/cancel` — best-effort cancel of an in-flight run. Sets a cancel flag the runner checks between batches.
- `GET /feeds/{id}/runs?limit=20` — recent run history (UI consumes this).

The Config API (`ct_api`) does not need to call into `ct_batch` — it reads `batch_feed_runs` directly for history, and the UI calls `ct_batch` only for manual-run/cancel.

---

## Config UI

New screen `Batch Feeds` (mirrors the CDC Mappings screen):

- **List view**: name, source, target, schedule, last run status, last run time, enabled toggle.
- **Form**: name, description, source type, source config (DB2: schema/table/where), target schema/table, load mode, watermark column, schedule cron, batch size.
- **Columns sub-form**: drag-to-order list of column mappings. "Introspect" button calls `ct_batch` (or `ct_api` proxying through) to fetch column list from the source.
- **Run history panel**: last N runs with status, duration, rows read/written, error message expandable.
- **Run now** button: POSTs to `ct_batch /feeds/{id}/run`.

---

## Decisions

1. **Target database**: `ct_data` (same DB the accumulator writes to). No new DB.
2. **Transform language**: reuse the `cdc_mappings` transform expressions verbatim — one mental model across CDC and batch.
3. **Cancellation**: cooperative only. The runner checks a cancel flag between batches; no mid-batch hard-kill.

## Still open

- **DB2 connection re-use** — `ct_csnx` already manages a DB2 connection. Share a pool via a tiny internal lib, or just open per-run in `ct_batch`? Leaning per-run (simpler, batch jobs are infrequent).
- **Auth for the control-plane API** — internal Docker network only, or token-protected? `ct-api` has no auth today, so consistent = none for now.

---

## Implementation order (when we're ready to build)

1. Alembic migration for the three tables.
2. SQLAlchemy models + Pydantic schemas + CRUD endpoints in `ct_api`.
3. `ct_batch` skeleton: scheduler + runner + DB2 source + full-refresh path. Manual trigger only.
4. Incremental load path + watermark plumbing.
5. UI screen.
6. Auto-create target table.
7. Run history UI panel + cancel.
