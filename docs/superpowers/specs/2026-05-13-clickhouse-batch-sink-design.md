# ClickHouse Batch Sink — Design

**Status:** Draft
**Date:** 2026-05-13
**Owner:** Daryl
**Related:**
- `2026-05-12-clickhouse-event-listener-design.md` (real-time event listener)
- `2026-05-05-event-store-snowflake-design.md`
- `docs/batch-feed-design.md`
- `docs/batch-feed-snowflake-snapshots.md`

## Goal

Add ClickHouse as a third destination for the batch-feed runner (`ct_batch`), alongside the existing `PostgresSink` and `SnowflakeSink`. Support all three load modes — `snapshot_append`, `full_refresh`, and `incremental` — so feeds of any shape can be evaluated against ClickHouse.

The primary value is parity with Snowflake on `snapshot_append`: feeds running in that mode will be writable to both destinations, enabling side-by-side analytical comparisons on the same daily-snapshot data.

## Non-goals

- Replacing Postgres or Snowflake as batch destinations.
- Adding `snapshot_append` or `incremental` support to `SnowflakeSink`. Snowflake stays `snapshot_append`-only; Postgres stays `full_refresh` + `incremental`.
- Per-feed override knobs for ClickHouse-specific tuning (TTLs, codec choice, replication settings). The default mapping is enough for the eval.
- Backfilling existing feed history into ClickHouse.

## Architecture

A new `ClickHouseSink` registered in `ct_batch/sinks/__init__.py` against the existing `SinkRegistry`. The runner (`ct_batch/runner.py`) is unchanged — it already drives any sink implementing the `Sink` protocol (`open / begin_run / write_batch / commit_run / rollback_run / close`).

```
ct_batch/
  sinks/
    base.py
    postgres.py
    snowflake.py
    clickhouse.py        ← NEW (single file, all three modes)
    __init__.py          (registers "clickhouse")
  config.py              (gains CLICKHOUSE_* env-backed fields)
  requirements.txt       (gains clickhouse-connect)
```

`feed.target_schema` maps to a ClickHouse **database** name. `feed.target_table` maps to a ClickHouse **table** name. ClickHouse has only two naming levels (`database.table`) — there is no analog to Postgres/Snowflake's three-level `database.schema.table`, so the schema is collapsed up into the database name.

The sink reuses the same `CLICKHOUSE_*` connection environment variables as the event-store listener; the `ct-batch` Docker Compose service gains them.

## Mode-by-Mode Behavior

### snapshot_append

Mirrors `SnowflakeSink.snapshot_append` semantics — daily DELETE-then-INSERT — but uses ClickHouse partition operations for the "delete today's data" step, which is both atomic and instant (no row scan, no mutation queue).

**Auto-created DDL:**
```sql
CREATE TABLE IF NOT EXISTS {db}.{table} (
    <feed columns>,
    snapshot_date Date
)
ENGINE = ReplacingMergeTree
PARTITION BY snapshot_date
ORDER BY ({pk_cols...}, snapshot_date)
```

If `feed.primary_key_columns` is empty, `ORDER BY snapshot_date`.

**Lifecycle:**

| Step | Action |
|---|---|
| `begin_run` | `CREATE DATABASE IF NOT EXISTS {db}`; auto-create table if requested; `ALTER TABLE {db}.{table} DROP PARTITION '{snapshot_date}'`. The DROP PARTITION is synchronous and effectively instant. |
| `write_batch` | One `client.insert("{table}", rows, column_names=[...])` per batch. `snapshot_date` is appended to every row. |
| `commit_run` | No-op (inserts already committed). |
| `rollback_run` | No-op (already-inserted rows for today will be wiped on the next successful `begin_run` for the same date). |

### full_refresh

Uses ClickHouse's atomic `EXCHANGE TABLES` to swap a freshly-loaded staging table into the target slot, mirroring `PostgresSink`'s `full_refresh` swap semantics.

**Auto-created DDL:**
```sql
CREATE TABLE IF NOT EXISTS {db}.{table} (
    <feed columns>
)
ENGINE = MergeTree
ORDER BY ({pk_cols...})    -- or tuple() if no PK columns
```

Staging table `<table>__stg` has identical DDL.

**Lifecycle:**

| Step | Action |
|---|---|
| `begin_run` | `CREATE DATABASE IF NOT EXISTS {db}`. `DROP TABLE IF EXISTS {db}.{table}__stg` (clears any abandoned prior-run staging). `CREATE TABLE {db}.{table}__stg (…) ENGINE = MergeTree …`. |
| `write_batch` | `client.insert("{table}__stg", rows, …)`. |
| `commit_run` | If target table exists: `EXCHANGE TABLES {db}.{table} AND {db}.{table}__stg` (atomic). Then `DROP TABLE {db}.{table}__stg` (the now-old data). If target does not exist: `RENAME TABLE {db}.{table}__stg TO {db}.{table}`. |
| `rollback_run` | `DROP TABLE IF EXISTS {db}.{table}__stg`. |

`EXCHANGE TABLES` is atomic on the Atomic database engine, which is the ClickHouse Cloud default.

### incremental

Insert-only with `ReplacingMergeTree(_version)` for eventual dedup. The runner already requires `primary_key_columns` to be non-empty for incremental loads (`PostgresSink.begin_run` raises if missing) — we'll reuse that guarantee.

**Auto-created DDL:**
```sql
CREATE TABLE IF NOT EXISTS {db}.{table} (
    <feed columns>,
    _version DateTime64(3)
)
ENGINE = ReplacingMergeTree(_version)
ORDER BY ({pk_cols...})
```

**Lifecycle:**

| Step | Action |
|---|---|
| `begin_run` | `CREATE DATABASE IF NOT EXISTS {db}`; auto-create table if requested. Raise if `feed.primary_key_columns` is empty. |
| `write_batch` | One `_version` value is computed once per `write_batch` call (`datetime.utcnow()`), appended to every row in the batch, and inserted with the feed columns. |
| `commit_run` | No-op. |
| `rollback_run` | No-op. |

Reads requiring point-in-time uniqueness should use `SELECT … FINAL` or `argMax(*, _version) GROUP BY pk_cols`. This is documented in the operator notes; we don't expose a query API.

## Type Mapping

DB2/Postgres-style source type names → ClickHouse type:

| Source | ClickHouse |
|---|---|
| `TEXT`, `VARCHAR`, `CHAR`, `CLOB` | `String` |
| `INTEGER`, `INT` | `Int32` |
| `SMALLINT` | `Int16` |
| `BIGINT` | `Int64` |
| `BOOLEAN` | `Bool` |
| `DATE` | `Date` |
| `TIME` | `String` (ClickHouse has no time-of-day type) |
| `TIMESTAMP` | `DateTime64(3)` |
| `TIMESTAMPTZ` | `DateTime64(3, 'UTC')` |
| `NUMERIC(p, s)`, `DECIMAL(p, s)` | `Decimal(p, s)` (precision/scale preserved) |
| `DOUBLE PRECISION`, `FLOAT`, `REAL` | `Float64` |
| anything else | `String` (catch-all, matches the Snowflake sink's fallback) |

Per-column nullability: if `column.nullable` is true, wrap the resolved type in `Nullable(T)`. Otherwise leave bare.

The mapping helper lives next to the sink (`_to_clickhouse_type` module-level function in `clickhouse.py`).

## Identifier Quoting

ClickHouse identifiers are case-sensitive. We preserve feed-provided case verbatim (no uppercasing, unlike the Snowflake sink which uppercases everything). Database, table, and column identifiers are always backtick-quoted at SQL-build time because they come from user input via the API and may contain characters that require escaping (e.g. hyphens). A small helper `_q(ident: str) -> str` doubles any embedded backticks and wraps in single backticks — mirroring the Snowflake sink's `_q` helper but with backticks instead of double quotes.

## Value Coercion

ClickHouse's `clickhouse-connect.insert()` accepts native Python types — `int`, `float`, `bool`, `str`, `datetime.datetime`, `datetime.date`, `decimal.Decimal`, and `None` — directly. Unlike Snowflake's `write_pandas` path, we do not need to ISO-stringify `date`/`datetime` values: `clickhouse-connect` handles the binary protocol correctly. No custom `_coerce_value` is required.

## Config

`ct_batch/config.py` gains:

| Variable | Default | Notes |
|---|---|---|
| `CLICKHOUSE_HOST` | `""` | Required at sink open() time |
| `CLICKHOUSE_PORT` | `8443` | Cloud HTTPS |
| `CLICKHOUSE_USER` | `""` | Required |
| `CLICKHOUSE_PASSWORD` | `""` | Required |
| `CLICKHOUSE_DATABASE` | `"default"` | Connection-default DB, not used for feed routing |
| `CLICKHOUSE_SECURE` | `true` | Always true for Cloud |

`requirements.txt` gains `clickhouse-connect>=0.7.0`.

## Deployment

`docker-compose.yml`'s existing `ct-batch` service environment block gains:

```yaml
CLICKHOUSE_HOST: ${CLICKHOUSE_HOST}
CLICKHOUSE_PORT: ${CLICKHOUSE_PORT:-8443}
CLICKHOUSE_USER: ${CLICKHOUSE_USER}
CLICKHOUSE_PASSWORD: ${CLICKHOUSE_PASSWORD}
CLICKHOUSE_SECURE: "true"
```

The `.env` already has `CLICKHOUSE_HOST/USER/PASSWORD` from the event-listener cutover, so no new operator setup is required at the env-var level. The ClickHouse user `ct_ingest` needs additional grants:

```sql
-- Allow creating per-feed databases and writing tables
GRANT CREATE DATABASE ON *.* TO ct_ingest;
GRANT CREATE TABLE, DROP TABLE, ALTER TABLE, INSERT, SELECT
   ON *.* TO ct_ingest;
```

(These are broader than the event-store's grants because feeds map to arbitrary databases. We can tighten by enumerating each feed's `target_schema` database explicitly if desired — out of scope here.)

## API + UI

### API

`ct_api/app/schemas/batch_feed.py`:
- `TargetType = Literal["postgres", "snowflake", "clickhouse"]`
- Validator: `snapshot_append` is allowed for `target_type in {"snowflake", "clickhouse"}` (not just snowflake).

`ct_api/app/api/routes/batch_feeds.py`:
- Same validator rule update in `update_batch_feed`.

The `target_type` column in the `batch_feeds` table is already `String(50)`, so no migration is needed.

### UI

`ct_config/src/types/batchFeed.ts`: add `'clickhouse'` to `TargetType`.

`ct_config/src/components/batchFeeds/BatchFeedForm.tsx`:
- Add `{ value: 'clickhouse', label: 'ClickHouse' }` to the target-type dropdown.
- Update the `LOAD_MODES` array so `snapshot_append`'s `requires` field accepts ClickHouse too. Cleanest: change `requires?: 'snowflake'` to `allowedTargets?: TargetType[]` and use `['snowflake', 'clickhouse']` for `snapshot_append`. The dropdown disable logic at line 278 changes from `mode.requires === 'snowflake' && watch('destination_type') !== 'snowflake'` to `mode.allowedTargets && !mode.allowedTargets.includes(watch('destination_type'))`.
- The existing Snowflake-only conditional fields (warehouse/database overrides) remain scoped to `destination_type === 'snowflake'`. ClickHouse needs no equivalent UI knobs for now.

`ct_config/src/lib/schemas/batchFeed.ts`: extend the zod target-type union if one exists.

## Per-feed target_config

For the eval, no per-feed ClickHouse knobs are needed. The default mapping (`target_schema → database`, `target_table → table`) is sufficient.

If overrides become useful later (`target_config.database` to redirect, `target_config.engine` to swap engines), they can be added non-breaking. Out of scope for this spec.

## Testing

`ct_batch/tests/test_clickhouse_sink.py` mirrors `tests/test_snowflake_sink.py`'s "stub the connector module + fake client" approach. Tests:

- `_to_clickhouse_type` unit tests covering each mapping row plus the `Nullable(...)` wrapper.
- `begin_run` for each mode: verify the SQL commands issued (CREATE DATABASE, CREATE TABLE with the correct engine, DROP PARTITION for snapshot_append, staging-table create for full_refresh).
- `write_batch` for each mode: row shape, column-name list, `snapshot_date` appended for snapshot_append, `_version` appended for incremental, empty-batch no-op.
- `commit_run` for full_refresh: verify EXCHANGE TABLES path when target exists, RENAME path when it doesn't, plus the post-swap DROP.
- `rollback_run` for full_refresh: verify staging is dropped.
- `incremental` raises if `feed.primary_key_columns` is empty.

Manual end-to-end (post-deploy):
1. Create a Snowflake `snapshot_append` feed already pointing at Snowflake. Clone it with `target_type = "clickhouse"` and the same column mappings.
2. Run both via the Run Now button.
3. Compare row counts and a sample of rows between the two destinations.
4. Repeat for `full_refresh` against a Postgres feed (target → ClickHouse).
5. Repeat for `incremental` (target → ClickHouse), then run a second time after new rows arrive at source and verify dedup with `SELECT … FINAL`.

## Error Handling

Inherits the runner's existing error contract:

- `open()` fails fast on missing `CLICKHOUSE_HOST/USER/PASSWORD` (raises `RuntimeError`). The runner marks the run failed and the operator sees the error in `batch_feed_runs.error_message`.
- Per-batch `insert()` failures propagate; the runner catches and calls `rollback_run`.
- `EXCHANGE TABLES` errors propagate the same way; `rollback_run` drops the staging table so the next attempt is clean.
- Cancellation is cooperative (runner checks between batches) — unchanged.

## Open Questions

None at design time. The ClickHouse user grants need to be applied before the first ClickHouse `full_refresh` or `incremental` feed runs (an operational step).

## Out of Scope

- Migrating existing feeds to ClickHouse en masse (operator decision, per-feed).
- A separate analytics endpoint or query API on top of ClickHouse.
- Sharded / replicated table engines (ClickHouse Cloud handles replication transparently; if we ever self-host, we'd revisit).
- Per-column codec/TTL overrides via `target_config`.
- Optimistic concurrency / per-row versioning beyond `ReplacingMergeTree(_version)` for incremental.
