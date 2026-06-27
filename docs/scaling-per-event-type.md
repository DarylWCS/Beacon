# Scaling proposal: per-event-type queues + per-type ClickHouse tables

> Status: **proposal / suggestions only — no code changed.** Captures how we'd
> evolve the current single-stream / single-table design into one queue and one
> raw ClickHouse table per event type, with an optional ReplacingMergeTree
> "current state" table for selected types.

## 1. Where we are today

```
CDC ──XADD──> ct.events ──┬── event-store-clickhouse (group) ─> ct_events.events
 (one stream)             ├── event-store-snowflake  (group) ─> Snowflake
                          ├── ct-accumulator         (group) ─> Cloud SQL ct_data
                          └── ct-entity              (group) ─> Cloud SQL ct_data
```

- **One Redis stream** `ct.events` carries *every* business event
  (`OUTPUT_STREAM=ct.events` in the CDC service).
- **Fan-out by consumer group**: each consumer is an independent group on that
  one stream, so they all see every event.
- **One ClickHouse table** `ct_events.events`
  (`ct_event_store/sinks/clickhouse.py`):

  ```sql
  ENGINE = ReplacingMergeTree(ingested_at)
  PARTITION BY toYYYYMM(timestamp)
  ORDER BY (event_type, timestamp, event_id)
  ```

  The whole event JSON is stored in a single `data String` column; only
  `event_id / event_type / timestamp / source` are promoted to columns.

Two things worth noting because they affect the redesign:

1. **The existing `ReplacingMergeTree(ingested_at)` is there for *ingest
   idempotency*** — Redis streams are at-least-once, so on redelivery the same
   `event_id` collapses on merge. This is a *different* job from the
   "latest-state-per-entity" ReplacingMergeTree you want for some types. Keep the
   two roles distinct (see §4).
2. The event store is **schema-agnostic** today (`data` is opaque JSON). Per-type
   *typed* tables mean we need a place to declare each type's columns (see §5).

## 2. Goals

1. **A queue per event type** — isolate volume so a burst in one type can't
   starve another, and let each type's consumers scale independently.
2. **A raw table per event type** in ClickHouse (append-only audit log, typed
   columns).
3. **A ReplacingMergeTree "current state" table for *some* types** — latest row
   per business entity (e.g. latest state per `task_id`).
4. Adding a new event type should be **mostly config, not new plumbing**.

## 3. Queue topology — three options

### Option A — CDC routes directly to typed streams
CDC publishes each event to `ct.events.<event_type>` instead of `ct.events`.

- ➕ No extra hop; cleanest steady state.
- ➖ The fan-out consumers that need *all* events (accumulator, entity, snowflake)
  must now subscribe to N streams and register a group on each — and re-subscribe
  when a new type appears. More moving parts on every consumer.

### Option B — Keep the firehose, add a router (recommended)
CDC keeps publishing to `ct.events` unchanged. A small new **`ct-router`**
service consumes `ct.events` and re-`XADD`s each event onto
`ct.events.<event_type>`.

```
CDC ─> ct.events ─┬─> ct-accumulator        (unchanged, reads firehose)
                  ├─> ct-entity             (unchanged, reads firehose)
                  ├─> ct-event-store-snowflake (unchanged)
                  └─> ct-router ─> ct.events.task_completed   ─> writer(task_completed)
                                ─> ct.events.item_movement    ─> writer(item_movement)
                                ─> ct.events.<type>           ─> writer(<type>)
```

- ➕ Existing consumers untouched; routing logic lives in exactly one place.
- ➕ Per-type ClickHouse writers get their own isolated, independently-scalable
  queue.
- ➖ One extra Redis hop + one new service to run.

### Option C — CDC dual-publishes
CDC writes both `ct.events` (firehose) and `ct.events.<type>` in the same loop.

- ➕ No new service.
- ➖ Couples routing into the CDC hot path and doubles its Redis writes; CDC has
  to own stream/group lifecycle.

**Recommendation: Option B.** It preserves the firehose for the genuinely
fan-out consumers (accumulator/entity are config-driven and fine on one stream),
while giving the ClickHouse write path real per-type isolation. The router is
~50 lines and is the single source of truth for "event_type → stream".

### Stream hygiene (applies to any option)
- Streams auto-create on first `XADD` (`mkstream`), but **consumer groups must be
  created explicitly** per stream — the per-type writer does this on startup.
- Add **`XADD … MAXLEN ~ N`** (or a periodic trimmer) per stream so they don't
  grow unbounded.
- Add a **dead-letter stream** per type (e.g. `ct.events.<type>.dlq`). Today a
  bad-JSON / missing-`event_id` message is silently `XACK`-dropped
  (`service.py:110-116`); a DLQ keeps poison messages for inspection.

## 4. ClickHouse table layout per type

For each event type, up to two tables in `ct_events`:

### 4a. Raw table — `ct_events.<type>_raw` (always)
Append-only audit log with **typed columns** promoted from the event `data`,
plus a `data String` fallback for anything unmapped.

```sql
CREATE TABLE ct_events.task_completed_raw (
    event_id     String,
    timestamp    DateTime64(3),
    source       LowCardinality(Nullable(String)),
    -- promoted, typed columns (from the type's config schema):
    task_id      Int64,
    employee_code LowCardinality(String),
    complete_date Date,
    -- fallback for unmapped fields:
    data         String,
    ingested_at  DateTime DEFAULT now()
)
ENGINE = ReplacingMergeTree(ingested_at)   -- keep RMT for INGEST IDEMPOTENCY
PARTITION BY toYYYYMM(timestamp)
ORDER BY (event_id)                         -- dedup key = event_id
TTL toDateTime(timestamp) + INTERVAL 18 MONTH   -- optional, per type
```

> Keep `ReplacingMergeTree(ingested_at)` ordered by `event_id` here purely so
> at-least-once redelivery collapses — same role it plays today. (If you'd rather
> the raw log be a pure immutable `MergeTree`, you instead need insert-block
> dedup or query-time dedup; RMT-on-event_id is the lowest-friction choice.)

### 4b. Current-state table — `ct_events.<type>_current` (only for some types)
Latest row per **business entity**, fed automatically by a Materialized View off
the raw table. This is the "some will also have a ReplacingMergeTree" you
described — note its key is the **entity id**, not `event_id`.

```sql
CREATE TABLE ct_events.task_current (
    task_id       Int64,
    employee_code LowCardinality(String),
    complete_date Date,
    timestamp     DateTime64(3),
    version       DateTime64(3)       -- e.g. source update ts, else ingested_at
)
ENGINE = ReplacingMergeTree(version)
ORDER BY (task_id);                   -- one row per entity

CREATE MATERIALIZED VIEW ct_events.task_current_mv TO ct_events.task_current AS
SELECT task_id, employee_code, complete_date, timestamp, ingested_at AS version
FROM ct_events.task_completed_raw;
```

- The writer only ever inserts into `*_raw`; ClickHouse maintains `*_current`
  through the MV. One write path, no dual-insert logic.
- **Query the current table with `FINAL`** (or `argMax` / `LIMIT 1 BY entity`) —
  ReplacingMergeTree dedup is eventual (happens on background merge), so a plain
  `SELECT` can still see pre-merge duplicates:

  ```sql
  SELECT * FROM ct_events.task_current FINAL WHERE task_id = 110249212;
  ```

### Backward compatibility
Keep the existing `ct_events.events` for the transition. Optionally expose a
union view so existing dashboards keep working while types migrate:

```sql
CREATE VIEW ct_events.events_all AS
SELECT event_id, timestamp, source, data FROM ct_events.task_completed_raw
UNION ALL
SELECT event_id, timestamp, source, data FROM ct_events.item_movement_raw;
-- …or use the merge('ct_events', '.*_raw') table function instead of a static view
```

## 5. Config model — make it declarative

Per-type plumbing should be driven from `ct_config` (managed via ct-api / the
Config UI), consistent with how CDC mappings already work. Extend the event-type
definition with:

| Field | Meaning |
|---|---|
| `stream_name` | defaults to `ct.events.<type>` |
| `clickhouse_columns` | list of `{ field, ch_type, nullable }` promoted from `data` |
| `enable_current_table` | bool — create the ReplacingMergeTree + MV |
| `current_entity_key` | column(s) the current table is `ORDER BY` (the business key) |
| `current_version_field` | column used as the RMT version (default `ingested_at`) |
| `retention_months` | optional TTL on the raw table |

With this in place, "add a new event type" = add a row of config; the router
starts routing it and the writer creates its tables on next refresh.

## 6. The per-type writer service — two deployment shapes

Generalize today's `ct_event_store` ClickHouse sink into a writer that targets
one type's stream + tables.

### Shape 1 — static, one compose service per type
Explicit `ct-writer-<type>` block, `EVENT_TYPE=<type>`.
- ➕ Dead simple, very visible, per-type resource limits/replicas.
- ➖ `docker-compose.yml` grows with every type; manual to add.

### Shape 2 — one dynamic orchestrator (recommended as you grow)
A single service reads the event-type registry from ct-api and spawns one
consumer worker (thread/async task) per configured type, refreshing on the same
`*_REFRESH_INTERVAL_S` pattern the accumulator/entity services already use. New
type in config → new worker, new stream group, tables ensured — no compose edit.
- ➕ Scales to many types with zero plumbing per type.
- ➖ One process owns many consumers; needs care around per-worker failure
  isolation and (eventually) horizontal sharding of types across replicas.

Either shape reuses the existing batching/flush/ack loop (`buffer.py`,
`service.py`) almost verbatim — the new parts are: schema-driven `ensure_ready`
(create `*_raw` + optional `*_current` + MV from config) and a `write_batch` that
maps `data` fields into the typed columns.

## 7. Suggested rollout (incremental, no big bang)

1. **Config first** — add the per-type fields in §5 (ct-api migration + UI). No
   runtime behavior change yet.
2. **Router** — stand up `ct-router` (Option B); it dual-feeds typed streams
   while the firehose keeps working.
3. **Pilot one high-volume type** — point a single per-type writer at it, create
   `*_raw` (+ `*_current` if wanted), validate counts against `ct_events.events`.
4. **Roll out remaining types**, then switch dashboards to the per-type tables /
   `events_all` view.
5. **Retire** the monolithic `events` table once nothing reads it (or keep it as
   an archive partition with a short TTL).

## 8. Gotchas to keep in mind

- **Two RMT roles, don't conflate them**: `*_raw` RMT = ingest idempotency on
  `event_id`; `*_current` RMT = latest-state on the *entity key*. Different
  `ORDER BY`, different version column.
- **Always read current-state tables with `FINAL`** (or `argMax`) — dedup is
  eventual.
- **Group creation is per stream** — the writer/orchestrator must `XGROUP CREATE`
  on each typed stream (`BUSYGROUP` = already exists, ignore, as today).
- **Trim the streams** (`MAXLEN`) and watch consumer-group lag
  (`XINFO GROUPS`) — more streams = more things to monitor.
- **Schema drift**: when a type's `data` gains a field, the typed column won't
  exist until `ensure_ready` runs an `ALTER TABLE ADD COLUMN`; until then it lives
  in the `data` fallback. Decide whether the writer auto-`ALTER`s or requires a
  config bump.
- **Partition count**: `PARTITION BY toYYYYMM` × many tables is fine; avoid
  high-cardinality partition keys per table.
```
