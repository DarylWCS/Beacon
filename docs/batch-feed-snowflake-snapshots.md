# Batch Feeds — Snowflake Sink + Snapshot Append

Status: **draft / proposal** — extends the existing batch feed service.

## What we're adding

A new feed pattern: **daily full snapshots** of a source, written to **Snowflake**, with a `snapshot_date` column auto-stamped on each row. Each daily run appends ~N rows; the table grows by N rows/day and represents an "as-of-date" history.

Concrete example: every night at 02:00, dump every pallet currently in the warehouse (~200k rows) into `ct_snapshots.pallet_state`, tagging each row with that day's date. Three months later you can query "what was the inventory on 2026-04-18".

## Why Snowflake (not Postgres)

| Concern | Postgres | Snowflake |
|---|---|---|
| 73M+ rows/year of denormalized snapshot data | works but $$ on Cloud SQL | columnar, cheap storage, designed for this |
| "Show me pallet count by day for last 90 days" | full table scan or careful indexing | fast — micro-partitions cluster naturally on `snapshot_date` |
| "What did the world look like on date X" | works | works, and well |
| Operational overhead | another db to babysit | already in the stack via `ct-event-store-snowflake` |
| OLTP features (FKs, triggers, MVCC) | yes | no, and we don't need any |

We already have Snowflake plumbing for events (key-pair auth, the connector, env-driven config). Reuse it.

## Design philosophy

Extend batch feeds rather than fork. ~80% of what we need is already there:

- Source protocol, DB2 source, source introspection
- APScheduler with timezone awareness, reconcile loop
- Run history, config snapshots, cancellation
- Config UI, run-now / cancel buttons

What's new: a **Sink abstraction** (mirror of Source), a **Snowflake sink**, and a third `load_mode` called `snapshot_append`.

## Schema changes

### `batch_feeds` — add three columns

| Column | Type | Notes |
|---|---|---|
| `target_type` | `text not null default 'postgres'` | `'postgres'` \| `'snowflake'` |
| `target_config` | `jsonb not null default '{}'::jsonb` | sink-specific. Postgres: empty (uses `target_schema`/`target_table` already). Snowflake: `{"database":"CT_SNAPSHOTS","schema":"PUBLIC","warehouse":"CT_INGEST_WH"}`. |
| `snapshot_date_column` | `text` | name of the auto-injected column. Defaults to `'snapshot_date'`. Only meaningful when `load_mode='snapshot_append'`. |

Migration: `005_add_target_type_and_snapshot.py`.

### `load_mode` — add `'snapshot_append'`

Update the check constraint:
```sql
load_mode in ('full_refresh', 'incremental', 'snapshot_append')
```

### `batch_feed_runs.config_snapshot` — extend

The runner already snapshots feed config on each run. Add `target_type`, `target_config`, and `snapshot_date_column` to that snapshot so the run history shows where data went. No DB schema change — `config_snapshot` is JSONB.

## The Sink protocol

```python
# ct_batch/sinks/base.py
from typing import Protocol

class Sink(Protocol):
    def open(self) -> None: ...
    def close(self) -> None: ...

    def begin_run(self, feed: BatchFeed, snapshot_date: date | None) -> None:
        """Called once at run start. Sink prepares whatever it needs:
        for Postgres full_refresh -> create staging; for Snowflake
        snapshot_append -> ensure target exists with snapshot_date column."""

    def write_batch(self, feed: BatchFeed, rows: list[dict], snapshot_date: date | None) -> int:
        """Bulk-write a batch. Returns rows written."""

    def commit_run(self, feed: BatchFeed) -> None:
        """For Postgres full_refresh -> truncate target + insert from staging.
        For snapshot_append -> no-op (each batch already committed)."""

    def rollback_run(self, feed: BatchFeed) -> None:
        """Best-effort cleanup on failure."""
```

This replaces the inline `ddl.py` calls in the current runner. Existing logic (advisory lock, run history, cancellation, source loop) stays in the runner.

### Sinks to implement

| Sink | Modes supported in v1 |
|---|---|
| `PostgresSink` | `full_refresh`, `incremental` (existing logic, refactored) |
| `SnowflakeSink` | `snapshot_append` only |

`SnowflakeSink + full_refresh/incremental` is left for later — Snowflake doesn't have the same upsert/swap patterns, and the user's stated need is snapshots. We don't pre-build for cases we don't need.

## Snowflake sink — implementation notes

**Connection**: reuse the same env-driven setup as `ct-event-store-snowflake`. Key-pair auth via `SNOWFLAKE_PRIVATE_KEY_PATH`; account/user/warehouse/db/schema/role from env. Mount the same `snowflake_key.p8` into `ct-batch`.

**Bulk write**: write each batch to an in-memory CSV/Arrow buffer, then `COPY INTO target FROM @stage` via a temporary stage. This is what the Snowflake docs recommend for bulk inserts and is **dramatically faster** than `executemany` (think 10–100x). The Python connector exposes `write_pandas` which does this for you if we feed it a DataFrame; otherwise `connector.cursor().execute_async("COPY INTO ...")` after staging.

**Auto-create**: on `begin_run`, ensure the target table exists with the column shape from `feed.columns` plus a `snapshot_date DATE NOT NULL` column. DB2 type → Snowflake type mapping table:

| DB2 | Snowflake |
|---|---|
| VARCHAR/CHAR/CLOB | VARCHAR |
| INTEGER/SMALLINT | NUMBER(10,0) |
| BIGINT | NUMBER(18,0) |
| DECIMAL/NUMERIC(p,s) | NUMBER(p,s) |
| DATE | DATE |
| TIMESTAMP | TIMESTAMP_NTZ |
| DOUBLE/REAL/FLOAT | FLOAT |

**Idempotency** (running twice on the same day): the natural design is *delete-then-insert by snapshot_date*. At `begin_run` for `snapshot_append`, issue:

```sql
DELETE FROM target WHERE snapshot_date = CURRENT_DATE();
```

Then append. Re-running the same day overwrites that day's snapshot rather than duplicating it. Cheap on Snowflake because it just rewrites the affected micro-partitions.

**snapshot_date timezone**: derived from the run's `started_at` interpreted in **America/Chicago** (the container's TZ), so "today's snapshot" matches the operator's calendar. Stored as a `DATE`, so no time component to confuse later analysis.

## Runner changes

The runner becomes mode-dispatching:

```python
SINK_REGISTRY = {"postgres": PostgresSink, "snowflake": SnowflakeSink}

def _run_inner(self, feed, triggered_by, cancel):
    sink = SINK_REGISTRY[feed.target_type](self._config)
    sink.open()
    try:
        snapshot_date = _today_in_tz(self._config.tz) if feed.load_mode == "snapshot_append" else None
        sink.begin_run(feed, snapshot_date)
        for batch in source.fetch(...):
            if cancel.is_set(): raise RunCancelled
            sink.write_batch(feed, mapped, snapshot_date)
            self._update_run_progress(...)
        sink.commit_run(feed)
    except:
        sink.rollback_run(feed)
        raise
    finally:
        sink.close()
```

Existing `_do_full_refresh` / `_do_incremental` collapse into this single body — the per-mode behavior moves into the sink.

## UI changes

In **Target** card on the feed form:

- Add **Target Type** dropdown — `Postgres (ct_data)` / `Snowflake`.
- Conditional fields:
  - Postgres → existing `target_schema` + `target_table`.
  - Snowflake → `database`, `schema`, `table`, optional `warehouse` override.
- Add `snapshot_date_column` input (default `snapshot_date`), only visible when load_mode is `snapshot_append`.

In **Load Mode** picker:

- Third button **Snapshot append** with hint "Append a daily snapshot — keeps full history per date."
- Disable `snapshot_append` when target is Postgres (until we implement it there too).
- Validation: `snapshot_append` requires `target_type='snowflake'`.

In **Run history**:

- New row in the expandable details: `Snapshot date` (only for snapshot_append runs, pulled from `config_snapshot`).
- Target line shows the qualified name appropriate to the type — `db.schema.table` for Snowflake.

## Compose changes

```yaml
  ct-batch:
    environment:
      # existing env...
      SNOWFLAKE_ACCOUNT: ${SNOWFLAKE_ACCOUNT}
      SNOWFLAKE_USER: ${SNOWFLAKE_USER}
      SNOWFLAKE_PRIVATE_KEY_PATH: /app/snowflake_key.p8
      SNOWFLAKE_PRIVATE_KEY_PASSPHRASE: ${SNOWFLAKE_PRIVATE_KEY_PASSPHRASE:-}
      SNOWFLAKE_WAREHOUSE: ${SNOWFLAKE_WAREHOUSE:-CT_INGEST_WH}
      SNOWFLAKE_ROLE: ${SNOWFLAKE_ROLE:-CT_INGEST_ROLE}
    volumes:
      - ./snowflake_key.p8:/app/snowflake_key.p8:ro
```

## Things deliberately out of scope (v1)

- **Retention** (drop snapshots older than N days). Easy follow-up — add `retention_days` to the feed and a post-load `DELETE WHERE snapshot_date < CURRENT_DATE - retention_days`. Not needed day one; Snowflake storage is cheap.
- **Snowflake `full_refresh` / `incremental`**. Implement when there's a use case. Patterns differ enough (CTAS for refresh, MERGE for incremental) to warrant their own design.
- **Multi-account / per-feed Snowflake credentials**. Single-account via env vars matches `ct-event-store-snowflake`. If we ever need multi-tenant, extend `target_config` with credential references.
- **Schema drift** — if you add a column to a feed mid-history, the snapshot table doesn't auto-evolve. Manual ALTER for now. Auto-ALTER is a future enhancement (and risky).

## Decisions

1. **Snowflake database**: `ct_snapshots` — separate from `ct_events` for blast-radius separation.
2. **Snapshot column name**: `snapshot_date` (default; still configurable per-feed).
3. **Same-day re-run policy**: **overwrite**. `begin_run` issues `DELETE FROM target WHERE snapshot_date = CURRENT_DATE_IN_TZ`, then appends. A re-run replaces today's snapshot rather than duplicating.
4. **Bulk method**: `write_pandas` from the Snowflake connector. Adds pandas + pyarrow to `ct_batch/requirements.txt`; in exchange we get fast COPY-INTO behavior with very little code.
5. **DDL responsibility**: auto-create matches the Postgres path. `auto_create_target=true` + `snapshot_append` → on first run, sink creates the target with the mapped column list plus `snapshot_date DATE NOT NULL`.

## Implementation order

1. Migration 005 (target_type, target_config, snapshot_date_column, load_mode check).
2. SQLAlchemy model + Pydantic schema + UI types updated.
3. Refactor existing logic in `runner.py` into a `PostgresSink` (no behavior change).
4. Add `SnowflakeSink` with `snapshot_append` only.
5. Runner dispatches to sink by `target_type`; mode handlers collapse into the sink interface.
6. UI: target-type dropdown, conditional fields, snapshot_append load mode, snapshot_date in run details.
7. Compose: Snowflake env vars + key mount on `ct-batch`.
8. End-to-end smoke test: pallet feed → 200k rows → `ct_snapshots.pallet_state` with today's date.

