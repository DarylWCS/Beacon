# Per-event-type router + raw tables (Option B, Slice 1) — design

> Status: **approved design, ready for implementation planning.**
> Parent proposal: `docs/scaling-per-event-type.md` (Option B).
> This spec covers **only Slice 1**: the router and per-type *raw* tables.
> Current-state ReplacingMergeTree tables, Materialized Views, and the config
> fields they need are explicitly **out of scope** (a later slice).

## 1. Goal

Split the single ClickHouse event store into **one Redis stream and one raw
ClickHouse table per event type**, so high-volume types are isolated and their
consumers scale independently — without per-type plumbing when a new type is
added.

Slice 1 delivers end-to-end value: events flowing into per-type `*_raw` tables,
with table columns derived from the event type's existing field config. It runs
**in parallel** with the existing monolithic event store so nothing breaks.

## 2. Current state (context)

- CDC publishes every business event to one stream `ct.events`
  (`ct_csnx/service.py:261`, `OUTPUT_STREAM=ct.events`).
- Fan-out is by consumer group: `ct-accumulator`, `ct-entity`,
  `event-store-snowflake`, `event-store-clickhouse` each read the firehose.
- `ct-event-store-clickhouse` writes all types into one table
  `ct_events.events`, `ReplacingMergeTree(ingested_at)` ordered by
  `(event_type, timestamp, event_id)` — the RMT exists for **ingest
  idempotency** under Redis at-least-once delivery
  (`ct_event_store/sinks/clickhouse.py`).
- Event types are already configured in `ct_config` with typed fields:
  `EventType{ name, fields:[{name, type}] }` where `type ∈
  {string, number, boolean, date}` (`ct_api/app/models/event_type.py`).
  `GET /api/v1/event-types` already returns each type **with its fields**
  (`ct_api/app/api/routes/event_types.py:24`) — no API change needed.
- ClickHouse runs locally (compose service `clickhouse`): host `clickhouse`,
  HTTP `8123`, db `ct_events`, user `ct` / `ct_local_pw`, plain HTTP.

## 3. Scope decisions (approved)

| Decision | Choice |
|---|---|
| First-slice scope | Router + per-type **raw** tables (no current-state tables yet) |
| Writer deployment | **Dynamic orchestrator** — one service spawns a worker per configured type, refreshing from ct-api |
| Existing monolith sink | **Run in parallel** — `ct-event-store-clickhouse` keeps filling `ct_events.events`; retire later |
| Raw table columns | Derived from existing `event_type.fields` (no new config) |
| Schema drift | Orchestrator **auto-`ALTER TABLE ADD COLUMN`** (additive only) |

## 4. Architecture

```
CDC ─XADD─> ct.events ─┬─ ct-accumulator              (unchanged)
                       ├─ ct-entity                   (unchanged)
                       ├─ ct-event-store-snowflake    (unchanged)
                       ├─ ct-event-store-clickhouse    (unchanged — fills ct_events.events, parallel)
                       └─ ct-router (NEW) ─XADD─> ct.events.<type> ─> ct-writer (NEW) ─> ct_events.<type>_raw
```

Two new services, each a focused unit reusing the existing
batch → flush → XACK consumer loop pattern from `ct_event_store`.

## 5. Component 1 — `ct-router` (new `ct_router/`)

**Purpose:** fan the firehose out into per-type streams. Nothing else.

- Consumes `ct.events` as a **new** consumer group `ct-router`
  (`XGROUP CREATE … BUSYGROUP`-tolerant, as the existing services do). Existing
  consumers are unaffected.
- **Registry-free routing**: for each message, parse JSON, read `event_type`,
  and `XADD ct.events.<event_type> {data: <original payload>}` with
  `MAXLEN ~ <cap>`. The router does **not** call ct-api — routing is purely by
  the event's own `event_type` string, so new/unknown types get a stream with
  zero plumbing.
- **Name sanitization / safety**: `event_type` must match `^[a-z0-9_]+$`. This
  prevents stream- and (downstream) table-name injection.
- **Bad messages**: invalid JSON, missing `event_type`, or `event_type` failing
  the regex → `XADD ct.events._dlq {data, reason}` then ack. No silent drops
  (improves on today's drop-on-bad-JSON behavior).
- **Delivery semantics**: at-least-once. A firehose message is `XACK`ed **only
  after** its typed-stream (or DLQ) `XADD` succeeds. On `XADD` failure: do not
  ack → Redis redelivers. Duplicate re-routing is harmless because the raw table
  dedups on `event_id`.

**Config (env):** `REDIS_URL`, `INPUT_STREAM=ct.events`, `CONSUMER_GROUP=ct-router`,
`CONSUMER_NAME`, `ROUTED_STREAM_PREFIX=ct.events.`, `DLQ_STREAM=ct.events._dlq`,
`STREAM_MAXLEN` (approx cap), `BATCH_COUNT`, `BLOCK_MS`.

## 6. Component 2 — `ct-writer` (new `ct_writer/`) — dynamic orchestrator

**Purpose:** keep one worker per configured event type writing its typed stream
into its `*_raw` ClickHouse table.

- **Refresh loop** (startup + every `REFRESH_INTERVAL_S`, mirroring
  `ct-accumulator`/`ct-entity`): `GET /api/v1/event-types`. For each type:
  1. **Ensure table**: create `ct_events.<name>_raw` if absent; if present, add
     any missing field columns via additive `ALTER TABLE … ADD COLUMN`.
  2. **Ensure group**: `XGROUP CREATE ct.events.<name> ct-writer …`
     (`BUSYGROUP`-tolerant, `MKSTREAM`).
  3. **Ensure worker**: if no worker is running for this type, start one.
- **Worker** (one per type): the existing buffer loop — `XREADGROUP` its stream,
  batch to `BATCH_SIZE`/`FLUSH_INTERVAL_S`, `INSERT` into `<name>_raw`, then
  `XACK`. Flush failure leaves messages unacked for redelivery; RMT collapses the
  resulting duplicates on `event_id`.
- **Type removed from config**: worker is left running and logged (YAGNI — no
  teardown logic this slice).
- **Concurrency model**: one worker per type as an async task or thread; each owns
  its own Redis + ClickHouse client. (Implementation plan picks threads vs async;
  the existing services are synchronous loops, so threads are the likely fit.)

**Config (env):** `REDIS_URL`, `CT_API_URL`, `ROUTED_STREAM_PREFIX=ct.events.`,
`CONSUMER_GROUP=ct-writer`, `CONSUMER_NAME`, `REFRESH_INTERVAL_S`, `BATCH_SIZE`,
`FLUSH_INTERVAL_S`, and the existing `CLICKHOUSE_*` set (host `clickhouse`, port
`8123`, db `ct_events`, user/pw, `secure=false`).

### Naming: slugification (added during implementation)

Real configured event types and fields are **human-readable names with spaces and
capitals** (e.g. `event_type` `"Shipment Line"`, field `"Pick Qty"`) — the CDC
mappings emit these names verbatim as the event's `event_type`. These are not
valid Redis stream names or ClickHouse identifiers. A single canonical `slug()` is
therefore applied **identically** by the router and the writer:

```python
import re
_SLUG_RE = re.compile(r"[^a-z0-9]+")
def slug(name: str) -> str:
    return _SLUG_RE.sub("_", name.lower()).strip("_")
```

- **Router**: routes to `ROUTED_STREAM_PREFIX + slug(event["event_type"])`. A
  missing/non-string `event_type` → DLQ `missing_event_type`; an `event_type`
  whose slug is empty (e.g. `""`, `"###"`) → DLQ `invalid_event_type`. (Replaces
  the earlier `^[a-z0-9_]+$` reject rule — names are now slugified, not rejected.)
- **Writer**: stream = `prefix + slug(event_type)`; table = `slug(event_type) +
  "_raw"`; column = `slug(field_name)`. The **value** for each column is still read
  from `event["data"]` by the **original** field name. Fields whose slug lands in
  `RESERVED` are skipped. `ensure_table`'s existing-column comparison is on slugs.
  Per-service isolation: `slug()` lives in the writer's `schema.py` and is imported
  by `clickhouse_writer.py` and `service.py`; the router carries its own copy.

Slug collisions between two distinct field names are not handled this slice (the
real config has none); a later slice can disambiguate if needed.

## 7. Raw table schema

Per type `<name>`:

```sql
CREATE TABLE IF NOT EXISTS ct_events.<name>_raw (
    event_id    String,
    timestamp   DateTime64(3),
    source      LowCardinality(Nullable(String)),
    <field_1>   Nullable(<mapped_type>),   -- one column per configured field
    ...
    data        String,                    -- full event JSON; fallback for unmapped fields
    ingested_at DateTime DEFAULT now()
)
ENGINE = ReplacingMergeTree(ingested_at)   -- ingest idempotency on event_id
PARTITION BY toYYYYMM(timestamp)
ORDER BY (event_id);
```

**Field type mapping** (all columns `Nullable`, because an event may omit a field):

| Config field type | ClickHouse type |
|---|---|
| `string` | `String` |
| `number` | `Float64` |
| `boolean` | `Bool` |
| `date` | `DateTime64(3)` |

**Row construction**: pull `event_id`, `timestamp`, `source` from the envelope;
each typed column from `event["data"][field_name]` (null if absent / uncoercible);
`data` = the full event JSON. Coercion failures fall back to null in the typed
column (the raw value is still preserved in `data`).

**Schema drift**: when config adds a field, the orchestrator's ensure step issues
an additive `ALTER TABLE … ADD COLUMN`. Until that runs, the value lives only in
`data`. Field removals and type changes are **not** handled this slice (the old
column is left in place).

## 8. Compose changes

Add two services to `docker-compose.yml`:

- `ct-router`: depends on `redis` (healthy). Env per §5.
- `ct-writer`: depends on `redis` (healthy), `ct-api` (healthy), `clickhouse`
  (healthy). Env per §6. Reuses the `CLICKHOUSE_*` hardcoded-local convention
  already used by `ct-event-store-clickhouse` (so cloud `.env` values can't
  override the local target).

No changes to existing services. `ct-event-store-clickhouse` keeps running.

## 9. Error handling summary

- **At-least-once + idempotency**: router acks after successful re-XADD; writer
  acks after successful insert; `event_id` RMT dedup absorbs redelivery dupes.
- **Poison messages**: router → DLQ stream, not dropped.
- **ClickHouse / API transient failures**: ensure-table and flush failures are
  logged and retried on the next loop/refresh; messages stay pending until a
  flush succeeds.
- **Startup ordering**: writer tolerates ct-api or ClickHouse not-yet-ready by
  retrying on its refresh interval (same posture as existing services).

## 10. Testing (pytest, mirroring `ct_event_store/tests`)

**Router:**
- `event_type` → stream-name mapping, including prefix.
- Sanitization: valid names pass; names with `.`/`/`/uppercase/empty → DLQ.
- Bad JSON / missing `event_type` → DLQ, message acked.
- Ack happens only after successful XADD (mock redis).

**Writer:**
- Field list → `CREATE TABLE` SQL: column names + correct type mapping for all
  four field types; `event_id`/`timestamp`/`source`/`data`/`ingested_at` present;
  correct engine/order/partition.
- Drift: existing table + new config field → emits `ALTER TABLE ADD COLUMN` for
  the new column only.
- Event → row mapping: present fields populate typed columns; absent/uncoercible
  fields become null but survive in `data`.
- Refresh: a newly-appeared type triggers ensure-table + ensure-group +
  start-worker (mocked redis/CH/api).

Redis interactions use `fakeredis` or mocks (consistent with existing tests);
ClickHouse client is mocked at the sink boundary.

## 11. Out of scope (future slices)

- Current-state `<type>_current` ReplacingMergeTree tables + Materialized Views.
- New config fields: `enable_current_table`, `current_entity_key`,
  `current_version_field`, per-type retention.
- Retiring the monolithic `ct_events.events` table / backward-compat union view.
- Worker teardown on type removal; per-type horizontal sharding across replicas.
- Stream trimming policy beyond a basic `MAXLEN ~` cap.
- Field removals / type changes (non-additive schema migration).
