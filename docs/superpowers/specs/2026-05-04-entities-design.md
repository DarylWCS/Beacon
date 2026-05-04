# Entities — Design

**Status:** Approved by user, ready for implementation plan
**Date:** 2026-05-04
**Author:** Claude (brainstorming session)

## Summary

Extend the existing `entity_trackers` concept with **mutable columns** that are written by event-driven update rules, plus a new worker service (`ct-entity`) that consumes the `ct.events` stream and applies those rules. Rename the user-facing concept to **Entities**. Remove the unused lifecycle/timing/output-event UI sections (their data fields stay in the schema for a future revisit).

The result: a user can declare an entity (e.g. "order"), define columns on it (e.g. `created_at`, `pick_count`, `total_value`), and configure rules that update those columns when business events arrive. The entity table acts as a pre-summarised operational read model — small, dense, fast to query for dashboards, and easy to replicate to Snowflake later as a dimension table for cross-entity analytics.

## Motivation

Today the codebase has three event-driven layers:

- **Events** (raw firehose, persisted by `ct-event-store`) — every business event, audit-grade, large.
- **Accumulators** (rolling aggregates by group, written by `ct-accumulator`) — counters/sums sliced by configurable group-by keys.

What's missing is **per-entity state**: the latest snapshot of one business object (an order, a shipment, a wave) with denormalised values that events update over its lifetime. Building this in Snowflake by re-aggregating raw events on every dashboard load is slow and expensive; building it on Postgres incrementally as events arrive is operationally simple and gives downstream analytics a small, dense, ready-to-join table.

The existing `entity_trackers` config in `ct_api/app/models/entity_tracker.py` was originally designed to be a lifecycle/journey tracker but never had a worker built. This design extends that schema with column rules (the actually requested feature), while deferring the lifecycle/timing/output-event runtime to a later iteration.

## Decisions log

| Decision | Choice | Reasoning |
|----------|--------|-----------|
| Relate to existing `entity_trackers`? | Extend (option C) | Same data shape, no point building a parallel concept. |
| Columns vs. lifecycle structure | Columns are top-level, parallel to `lifecycle_events` | Avoids forcing every column-updating event to be a lifecycle stage. |
| Update vocabulary | Fixed declarative ops only — `set`, `set_first`, `increment`, `max`, `min` | Simple to UI, simple to test, avoids the silent-failure footguns we've already hit with expression engines. |
| Storage | JSONB column on a generic `entities` table | No DDL on column add/remove; matches the JSON-heavy pattern used elsewhere in the codebase (CDC mappings, accumulator group_by, etc.). |
| Database | Postgres (Cloud SQL `ct_data`) | Workload is OLTP per-row read-modify-write; Snowflake is the wrong shape for it. Snowflake gets a periodic replica of the entity table for analytics. |
| Service | New container `ct-entity`, mirrors `ct-accumulator` pattern | Clean separation of concerns; entity rules and accumulator rules will evolve independently. |
| Scope | **Scope 1: columns only** | Defer lifecycle stage tracking, timing metrics, and output-event emission to a follow-up. |
| UI label | Rename "Entity Trackers" → "Entities" (label only, code paths unchanged) | The page no longer "tracks" — it defines mutable records. |
| Lifecycle/timing/output UI sections | Remove fully from the form | Avoid confusing users with deferred features. Data fields stay in schema. |
| Migration mechanism | Direct SQL DDL script + Alembic version file | Matches existing pattern (`001_add_trigger_fields.py`). Initialising Alembic properly is out of scope here. |

## Data model

### `entity_trackers` extension

Add one column:

```sql
ALTER TABLE entity_trackers ADD COLUMN columns JSONB NOT NULL DEFAULT '[]'::jsonb;
```

Each element of `columns` is a column declaration:

```yaml
name: pick_count                # JSON key under entities.data
type: integer                   # string | integer | decimal | timestamp | boolean
description: "..."              # optional
rules:
  - event_type: pick_event
    op: increment
    source: { kind: literal, value: 1 }
  - event_type: cancellation_event
    op: set
    source: { kind: literal, value: 0 }
```

Source kinds:

| `kind`            | Required fields | Meaning                                                 |
|-------------------|-----------------|---------------------------------------------------------|
| `literal`         | `value`         | Hardcoded constant. Type must match column type.        |
| `event_field`     | `field`         | Dotted path rooted at the **event object** (not just `data`), e.g. `data.qty` for `event.data.qty`, or `source` for the top-level `source` field. |
| `event_timestamp` | (none)          | The wrapper `timestamp` field set by `ct-csnx` on every event (equivalent to `event_field` with `field: "timestamp"`, given its own kind for ergonomics). |

The same dotted-path convention applies to `entity_trackers.key_field` — it is resolved relative to the event object, so a `key_field` of `data.order_id` reads `event.data.order_id`. This keeps path resolution consistent across the tracker config.

Operations:

| `op`         | Effect                                                                                         | Idempotent? |
|--------------|------------------------------------------------------------------------------------------------|-------------|
| `set`        | Overwrite column value with source value.                                                      | Yes         |
| `set_first`  | If column is currently null/missing, set to source value. Otherwise no-op.                     | Yes         |
| `increment`  | `column = (column or 0) + source_value`. Source must resolve to a numeric type.                | **No**      |
| `max`        | `column = max(column, source_value)` (treats null column as -inf for first write).             | Yes         |
| `min`        | `column = min(column, source_value)` (treats null column as +inf for first write).             | Yes         |

The five-op vocabulary is fixed for v1. Adding an `expression` op later is a backwards-compatible addition; not in scope here.

### New `entities` table

```sql
CREATE TABLE entities (
  tracker_id  VARCHAR(50) NOT NULL REFERENCES entity_trackers(id) ON DELETE CASCADE,
  entity_key  VARCHAR(200) NOT NULL,
  data        JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (tracker_id, entity_key)
);

CREATE INDEX entities_updated_at_idx ON entities (updated_at);
```

- Lives in the existing `ct_data` Cloud SQL database alongside accumulator data.
- `data` is a flat JSON object whose keys match column names declared on the tracker. Values are stored using their declared types (JSON has no native timestamp/decimal — those are stored as ISO 8601 strings and numeric strings respectively, parsed on read).
- No write API for end-users; only the `ct-entity` worker writes here. The Config API exposes read-only endpoints.

### Auto-create

If an event arrives whose `entity_key` field has a value but no row exists in `entities` for `(tracker_id, entity_key)`, the worker inserts a row with `data = '{}'` and then applies the rules. This makes `set_first` on a `created_at` column naturally idempotent: whichever event arrives first wins, regardless of which event type it was.

### Type coercion

Before writing, the worker coerces the resolved source value to the column's declared type:

- **string** — `str(value)`.
- **integer** — `int(value)`. String inputs accepted if they parse cleanly.
- **decimal** — Python `Decimal`, stored as a JSON number (or numeric string for precision).
- **timestamp** — ISO 8601 datetime in UTC, stored as a string. Strings parsed with `datetime.fromisoformat` (handles `Z` suffix on 3.11+).
- **boolean** — `bool(value)` with explicit handling of `"true"/"false"/"1"/"0"` strings.

On hard mismatch (e.g. `int("not-a-number")`), the worker logs a warning and **skips that single rule**. Other rules on the same event still apply.

## Worker — `ct-entity` service

### Configuration

Environment variables (mirrors `ct-accumulator`):

```
REDIS_URL=redis://redis:6379
INPUT_STREAM=ct.events
CONSUMER_GROUP=ct-entity
CT_API_URL=http://ct-api:8001/api/v1
TRACKER_REFRESH_INTERVAL_S=30
CLOUD_SQL_INSTANCE=csnx-test:us-central1:prodbox
DB_NAME=ct_data
DB_USER=csnx
DB_PASSWORD=<from secret>
GOOGLE_APPLICATION_CREDENTIALS=/app/credentials.json
```

Compose service definition mirrors `ct-accumulator` exactly: same image build pattern, same healthcheck, same volume mount for the Cloud SQL credentials JSON.

### Startup

1. Connect to Redis. Create consumer group `ct-entity` on `ct.events` with `MKSTREAM` (idempotent — safe to call on every start).
2. Initialise the Cloud SQL connector and prepare a connection pool (matches `ct_accumulator/db.py`).
3. Fetch active trackers via `GET /api/v1/entity-trackers?active=true`.
4. Build an in-memory **routing index**: `{event_type → [(tracker, column, rule), ...]}` so each incoming event maps to the relevant rules in O(1).

If the Config API is unavailable at start, the worker logs and retries every `TRACKER_REFRESH_INTERVAL_S` seconds (same pattern as `ct-csnx` for CDC mappings).

### Event loop

```
loop:
    msgs = XREADGROUP COUNT=100 BLOCK=2000 ms
    for msg in msgs:
        event = json.loads(msg.body)
        for tracker in trackers_listening_to(event.event_type):
            entity_key = nested_get(event, tracker.key_field)
            if entity_key is None or entity_key == "":
                continue                                # silent skip, debug log
            rules = applicable_rules(tracker, event.event_type)
            try:
                apply_event_to_entity(tracker, entity_key, rules, event)
            except DBError:
                rollback; do not XACK; break to next poll
        XACK msg
```

A tracker refresh loop runs in a background thread/task and replaces the routing index every `TRACKER_REFRESH_INTERVAL_S`.

### Per-event update transaction

For one event firing N rules on one entity:

1. `BEGIN`
2. `INSERT INTO entities (tracker_id, entity_key, data) VALUES ($1, $2, '{}') ON CONFLICT DO NOTHING` — ensure row exists.
3. `SELECT data FROM entities WHERE tracker_id=$1 AND entity_key=$2 FOR UPDATE` — read current state under row lock.
4. **In Python**, apply each rule in declaration order against the current `data` dict, performing type coercion. Build a new `data` dict.
5. `UPDATE entities SET data=$3, updated_at=now() WHERE tracker_id=$1 AND entity_key=$2`.
6. `COMMIT`, then Redis `XACK`.

Doing the update logic in Python (rather than composed `jsonb_set` SQL) keeps the rule semantics in one place and makes the worker straightforwardly unit-testable. The cost is one extra round trip per event (read + write rather than write only), which is fine at the expected throughput.

### Concurrency

v1 runs a single worker instance with a single consumer in the consumer group. Throughput is bounded by sequential Postgres round-trips; back-of-envelope this handles thousands of events per second, which exceeds the expected CDC firehose by a wide margin.

Scaling path (deferred): bump compose `replicas` for `ct-entity`. The Redis consumer group already supports multiple consumers, and `SELECT FOR UPDATE` already serialises per-entity. No code changes needed beyond replicas.

### Idempotency / replay

- `set`, `set_first`, `max`, `min` are naturally idempotent. Replay produces the same final state.
- `increment` is **not** idempotent. The window for double-counting is the time between `COMMIT` and `XACK` (sub-millisecond in practice). Worker crash within that window causes Redis to redeliver the message and the `increment` runs twice.
- v1 accepts this as a known limitation, documented in the runbook. A follow-up can add a `processed_events(event_id, tracker_id, processed_at)` dedup table with a TTL cleanup job.

### Error handling

| Condition                              | Behaviour                                                                                     |
|----------------------------------------|----------------------------------------------------------------------------------------------|
| Missing `key_field` on event payload   | Debug log; skip the event for this tracker (other trackers still process it).                |
| Missing `event_field` source path      | Debug log; skip this rule (other rules on the same event still apply).                       |
| Type coercion failure                  | Warning log with column name + value; skip this rule.                                        |
| DB error on update                     | Rollback the transaction; do **not** `XACK`; surface to caller. Message redelivers.          |
| Same message redelivered ≥ 5 times     | Log `PoisonMessageEvent` with full event payload + tracker IDs; `XACK` to drop. Threshold via env. |

## API changes

### Existing routes (extended)

`/api/v1/entity-trackers` CRUD endpoints continue to work. The Pydantic schemas gain a `columns: list[EntityColumn] = []` field. Existing trackers without `columns` parse fine (default `[]`). Update payloads can omit `columns` to leave them unchanged.

The Pydantic models for column types and rules:

```python
class ColumnType(str, Enum):
    STRING = "string"
    INTEGER = "integer"
    DECIMAL = "decimal"
    TIMESTAMP = "timestamp"
    BOOLEAN = "boolean"

class Operation(str, Enum):
    SET = "set"
    SET_FIRST = "set_first"
    INCREMENT = "increment"
    MAX = "max"
    MIN = "min"

class SourceKind(str, Enum):
    LITERAL = "literal"
    EVENT_FIELD = "event_field"
    EVENT_TIMESTAMP = "event_timestamp"

class ColumnRuleSource(BaseModel):
    kind: SourceKind
    field: str | None = None      # required when kind == event_field
    value: Any | None = None      # required when kind == literal

class ColumnRule(BaseModel):
    event_type: str
    op: Operation
    source: ColumnRuleSource

class EntityColumn(BaseModel):
    name: str
    type: ColumnType
    description: str = ""
    rules: list[ColumnRule] = []
```

Validation:
- Column `name` must be unique within a tracker, must be a valid identifier (`^[a-zA-Z_][a-zA-Z0-9_]*$`).
- A `literal` source value must be coercible to the column's declared type; rejected at config-write time.
- An `event_field` source field path must be a non-empty dotted string.
- For `increment`, source must resolve to a numeric column (int/decimal); rejected for string/boolean/timestamp columns.

### New read endpoints

```
GET  /api/v1/entities?tracker_id=<id>&limit=<int>&offset=<int>
GET  /api/v1/entities/{tracker_id}/{entity_key}
```

Response shape:

```json
{
  "tracker_id": "ord",
  "entity_key": "ORD-12345",
  "data": {
    "created_at": "2026-04-11T13:24:55Z",
    "pick_count": 7,
    "total_value": "189.50"
  },
  "created_at": "2026-04-11T13:24:55Z",
  "updated_at": "2026-04-12T08:11:02Z"
}
```

No write endpoints. Entities are write-only via the `ct-entity` worker.

No filtering by column values in v1. Add when a real use case demands it.

## UI changes

`ct_config/src/pages/entityTrackers/` and `ct_config/src/components/entityTrackers/`:

- **Label rename** "Entity Trackers" → "Entities" everywhere it appears in the UI (sidebar nav, page titles, button labels). File paths and route paths stay `entityTrackers` / `/entity-trackers` to avoid an unrelated rename diff.
- **Form: remove three sections** entirely:
  - Lifecycle Events
  - Timing Metrics
  - Output Event Type
- **Form: add Columns section.** Visual style mirrors the Field Mappings section of the CDC mapping form.
  - Each column row: `name` input, `type` dropdown, `description` short input, with an expandable Rules sub-section beneath.
  - Each rule row: `event_type` dropdown (populated from `useEvents()`), `op` dropdown, `source kind` dropdown, and a context-sensitive value input (literal value / event_field path / nothing for `event_timestamp`).
  - "+ Add rule" button at the bottom of each column's rules list.
  - "+ Add column" button at the bottom of the section.
- **Form keeps:** `name`, `entity_type`, `key_field`, `description`, `active` toggle. Removes `group_by` (no longer relevant in scope 1; can be re-added if a column-level grouping use case emerges).
- **Validation surfacing:** the same `handleInvalid` notification pattern we just shipped in `CDCMappingForm.tsx` should be used here, since column rules will hit the same silent-validation footguns.

A new entity instance viewer is **out of scope for v1**. The new `GET /api/v1/entities` endpoints are exposed for ad-hoc inspection (curl, Postman) and for downstream tools; a UI to browse entity rows is a follow-up.

## Migration

`docs/migrations/2026-05-04-entities.sql`:

```sql
BEGIN;

ALTER TABLE entity_trackers
  ADD COLUMN IF NOT EXISTS columns JSONB NOT NULL DEFAULT '[]'::jsonb;

CREATE TABLE IF NOT EXISTS entities (
  tracker_id  VARCHAR(50) NOT NULL REFERENCES entity_trackers(id) ON DELETE CASCADE,
  entity_key  VARCHAR(200) NOT NULL,
  data        JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (tracker_id, entity_key)
);

CREATE INDEX IF NOT EXISTS entities_updated_at_idx ON entities (updated_at);

COMMIT;
```

Apply via `psql` through the Cloud SQL Auth Proxy (port 5555), matching the existing pattern for the `trigger_field/trigger_from/trigger_to` columns. Also commit an Alembic version file (`ct_api/alembic/versions/002_add_entities_columns.py`) so the change is recorded for when Alembic is properly initialised.

## Out of scope (deferred)

- **Lifecycle stage tracking + `entity_states` runtime.** The model still exists but the new worker doesn't write to it.
- **Timing metrics computation.** Deferrable: any pair of timestamp columns can produce these in SQL when needed.
- **Synthetic `output_event_type` emission.** Deferrable; orthogonal to columns.
- **Expression-based update op.** Add only if a real case can't be expressed with the five-op vocabulary.
- **Filtering entities by column value via API.** Add when needed.
- **Entity browser UI.** Add when needed.
- **Increment dedup table.** Acceptable risk window (sub-ms) for v1; revisit if real cases bite.
- **Multi-consumer scale-out.** Architecture supports it (Redis consumer groups + row-level locks); operationally enabled by bumping replicas, no code change.
- **Formal Alembic initialisation against the live DB.** Outstanding from earlier work; not introduced or fixed here.

## Open questions

None blocking implementation. Two small things to confirm during build:

1. Whether the `description` column on `EntityColumn` is worth surfacing in the UI v1 or if we hide it (lower noise, no behaviour change).
2. Whether to expose pagination metadata (`total`, `has_more`) on `GET /api/v1/entities` or keep the response a bare list. Either is fine; default to bare list unless the UI grows a paginated view.

## Implementation order (suggested)

1. SQL migration + Alembic version file. Apply manually.
2. Backend: extend `EntityTracker` model + Pydantic schemas + CRUD validation. Unit-test the column/rule validation.
3. Backend: new `Entity` model + `GET` endpoints. Unit-test.
4. Worker: scaffold `ct_entity/` directory mirroring `ct_accumulator/`. Implement event loop, routing index, per-event update transaction. Unit-test rule application logic in isolation.
5. Compose: add `ct-entity` service. Verify end-to-end with a single test tracker against a real event.
6. UI: rename label to "Entities", remove the three deprecated sections, add the Columns section. Wire up form validation.
7. Smoke test: define a simple "order" entity with `created_at`, `pick_count`, `total_value`; emit synthetic events; verify `entities` table populates correctly.
