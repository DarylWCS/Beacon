# Current-state tables + Materialized Views (Option B, Slice 2) — design

> Status: **approved design, ready for implementation planning.**
> Parent proposal: `docs/scaling-per-event-type.md` (Option B, §4b).
> Builds on Slice 1 (`docs/superpowers/specs/2026-06-27-per-event-type-router-design.md`):
> the router + per-type `*_raw` tables already exist and run in compose.

## 1. Goal

For event types that represent a mutable business entity, maintain a **latest-row-per-entity** ClickHouse table (`<slug>_current`) alongside the append-only `<slug>_raw` log, kept up to date automatically by a Materialized View. Which types get one — and on what entity key / version — is **configured per event type** and managed from the Config UI.

This is additive: types without it configured are unaffected; the `_raw` tables and the rest of the pipeline are unchanged.

## 2. Scope decisions (approved)

| Decision | Choice |
|---|---|
| Population | **Materialized View** — writer still inserts only into `_raw`; ClickHouse propagates to `_current` |
| Version column (RMT) | **`ingested_at`/`now()` by default, optional config field override** |
| Entity key | **Composite** — an ordered list of fields |
| UI | **API + UI** — new controls in `EventForm` |
| Config change after creation | **No auto-migration** — warn + manual drop (YAGNI this slice) |

## 3. Config model (ct_config / ct-api / UI)

### 3a. Schema
Add three columns to `event_types` (mirroring the composite-key pattern from
`004_add_composite_entity_keys.py`, which stores lists as JSONB):

| Column | Type | Default | Meaning |
|---|---|---|---|
| `enable_current_table` | Boolean | `false` | whether to maintain a `_current` table |
| `current_entity_key` | JSONB (list of str) | `'[]'` | ordered field names forming the entity key |
| `current_version_field` | String, nullable | `NULL` | field whose value is the RMT version; `NULL` ⇒ ingestion time |

**Application reality:** per `CLAUDE.md`, Alembic has not been initialized against
the live Cloud SQL `ct_config` (the `cdc_mappings` trigger fields were added by
direct `ALTER TABLE`, with an unused migration file kept for record). Follow that
same established approach here:
1. Add an Alembic file `007_add_current_table_config.py` (down_revision = current
   head, `006`) for record/parity, with `upgrade()`/`downgrade()` as above.
2. Actually apply the columns to `ct_config` with idempotent direct DDL:
   ```sql
   ALTER TABLE event_types ADD COLUMN IF NOT EXISTS enable_current_table boolean NOT NULL DEFAULT false;
   ALTER TABLE event_types ADD COLUMN IF NOT EXISTS current_entity_key jsonb NOT NULL DEFAULT '[]'::jsonb;
   ALTER TABLE event_types ADD COLUMN IF NOT EXISTS current_version_field varchar;
   ```
   run via the Cloud SQL Auth Proxy on `localhost:5555` (the documented path for
   ad-hoc DDL). The implementation plan captures this as an explicit step with the
   exact command.

### 3b. API (`ct_api`)
- `EventType` SQLAlchemy model + `EventTypeResponse`/`Create`/`Update` Pydantic
  schemas gain the three fields. `_to_response` includes them.
- **Validation** (on create/update): if `enable_current_table` is true, then
  `current_entity_key` must be non-empty, and every name in `current_entity_key`
  plus `current_version_field` (when set) must match a field `name` on the type.
  Violations → HTTP 422. When `enable_current_table` is false the other two are
  accepted as-is (ignored downstream).

### 3c. UI (`ct_config` `EventForm.tsx` + zod schema + types)
- Add a "Current-state table" card after Fields.
- An **enable** toggle. When on, reveal:
  - **Entity key**: multi-select / ordered chip list populated from the type's own
    `fields[].name` (composite). Required when enabled.
  - **Version field**: optional single-select from the type's `fields[].name`
    (empty = "use ingestion time").
- `eventTypeSchema` (zod) gains the three fields with the same cross-field rule as
  the API (entity key non-empty + members exist among fields when enabled).
- `types/event.ts` and `api/events.ts` carry the new fields through create/update.

## 4. ClickHouse objects (created by ct-writer)

For an enabled type with slug `s`, configured entity key `[k1, k2, …]`, and
optional version field `v`:

```sql
CREATE TABLE IF NOT EXISTS ct_events.<s>_current (
    <field columns: same Nullable typed columns as <s>_raw>,
    version DateTime64(3)
)
ENGINE = ReplacingMergeTree(version)
ORDER BY (<slug(k1)>, <slug(k2)>, ...);

CREATE MATERIALIZED VIEW IF NOT EXISTS ct_events.<s>_current_mv
TO ct_events.<s>_current AS
SELECT <field columns>,
       <slug(v) if v set, else now()> AS version
FROM ct_events.<s>_raw;
```

- `_current` holds the same typed field columns as `_raw` (the entity-key columns
  are among them), plus a `version` column. It does **not** carry `event_id` /
  `data` / `ingested_at`.
- The MV fires on every insert into `_raw` and writes the projected row into
  `_current`; `ReplacingMergeTree(version)` keeps the max-version row per entity.
- **Backfill** (one-time, on first creation of `_current`): an MV only sees rows
  inserted after it exists, so immediately after creating the table + MV the
  writer runs:
  ```sql
  INSERT INTO ct_events.<s>_current
  SELECT <field columns>,
         <slug(v) if v set, else ingested_at> AS version
  FROM ct_events.<s>_raw;
  ```
  (Backfill uses `ingested_at` for the default version since historical rows
  already have it; live MV rows use `now()`. Both are monotonic with arrival, so
  latest-wins holds.)

**Reading current state**: `SELECT … FROM ct_events.<s>_current FINAL …` (RMT dedup
is eventual; `FINAL` or `argMax`/`LIMIT 1 BY` collapses pre-merge duplicates).

## 5. ct-writer changes

The orchestrator already fetches event types (now including the three new fields)
and ensures `_raw` per type. Extend the per-type ensure step:

1. As today: ensure `_raw` (create + additive `ALTER`).
2. **If `enable_current_table`:** ensure `_current` (create with RMT + composite
   `ORDER BY`), ensure the MV, and — only when `_current` was newly created this
   call — run the backfill `INSERT`. Use `system.tables` existence to decide
   "newly created" so backfill runs at most once.
3. The per-type **worker write path is unchanged** — it still inserts only into
   `_raw`.

**Config-change handling**: if `_current`/MV already exist but the configured
entity key or version field differs from the live table's `ORDER BY` / MV
definition, log a warning and leave the existing objects in place (no
auto-migration this slice). Newly enabling a type works fully.

> Note: if a `current_entity_key` references a field that does not exist on the
> type (e.g. applied out-of-band, bypassing the API validation), the `CREATE
> TABLE` will reference a missing column and fail. This wedges only that one
> type's `_current` creation — the orchestrator logs it and retries that type on
> the next reconcile; other types and the `_raw` write path are unaffected.

New pure helpers live in the writer's `schema.py` (so they're unit-testable and
reuse the existing `slug()`):
- `build_create_current_table_sql(db, slug, fields, entity_key)`
- `build_current_mv_sql(db, slug, fields, version_field)`
- `build_current_backfill_sql(db, slug, fields, version_field)`

`ensure_current(event_type, fields, entity_key, version_field)` on
`ClickHouseWriter` runs the three statements (create table, create MV, backfill if
newly created), mirroring `ensure_table`.

## 6. Error handling

- Ensuring `_current`/MV/backfill is wrapped like `ensure_table`: a failure is
  logged and retried on the next reconcile; it must not prevent `_raw` writing or
  other types from starting.
- A type enabled with an empty/invalid entity key should never reach the writer
  (API validation blocks it); defensively, the writer skips `_current` creation
  and logs a warning if `current_entity_key` is empty.
- Idempotency: all DDL uses `IF NOT EXISTS`; backfill is gated on first creation.

## 7. Testing

**ct_api**
- Migration upgrade/downgrade adds/removes the three columns.
- Schema round-trip: create/read/update a type with the new fields.
- Validation: enabling with empty entity key → 422; entity-key/version-field names
  not in `fields` → 422; valid config → 200.

**ct_writer** (pure builders + orchestrator, mocked CH client)
- `build_create_current_table_sql`: RMT engine, `version` column, composite
  `ORDER BY` with slugged key columns, typed field columns.
- `build_current_mv_sql`: `TO <s>_current`, `FROM <s>_raw`, version expr =
  slugged field when set, `now()` when not.
- `build_current_backfill_sql`: version expr = slugged field when set,
  `ingested_at` when not.
- `ensure_current`: issues create-table + MV always; backfill only when the table
  was newly created (fake client reports table absent then present); skipped
  entirely when entity key empty.
- Orchestrator: a type with `enable_current_table` true triggers `ensure_current`;
  a type with it false does not.

**ct_config**
- `EventForm` renders the toggle; entity-key/version controls appear only when
  enabled and are populated from the type's fields; zod validation blocks enable
  with empty entity key; values round-trip through submit.

## 8. Out of scope (future)

- Auto-migration when entity key / version field changes after creation
  (drop + recreate `_current` + MV + re-backfill).
- Retiring the monolithic `ct_events.events` table.
- Slug-collision disambiguation for entity-key field names.
- Exposing `_current` through any read/query API or dashboard (this slice only
  produces the tables; querying is ad-hoc via ClickHouse).
