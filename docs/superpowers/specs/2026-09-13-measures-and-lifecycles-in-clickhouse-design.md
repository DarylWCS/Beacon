# Measures and Entity Lifecycles in ClickHouse — retiring ct-accumulator and ct-entity — Design

**Status:** Draft — four decisions open (Phase 0 of the plan)
**Date:** 2026-09-13
**Owner:** Daryl
**Related:**
- `2026-06-28-metrics-serving-layer-design.md` (the `/values` path this builds on)
- `2026-06-27-current-state-tables-design.md` (`<type>_current`)
- `2026-09-12-cdc-replica-feeds-design.md` (`<table>_current` / `_raw` replicas)
- `2026-09-13-postgres-to-docker-design.md` (what remains in `ct_data` afterwards)

## Goal

Remove the two stream consumers that maintain derived state in Postgres — `ct-accumulator` (running totals) and `ct-entity` (one JSONB row per business entity) — and land the two ideas behind them where they belong in a ClickHouse-centred control tower:

- **Measures.** The `accumulators` configuration already drives query-time aggregation over the ClickHouse event tables through `GET /values`. Keep that as the model, fix what is half-finished around it (`filter`, formula functions, stale metrics), and add pre-aggregation only when a card needs it — as a refreshable materialized view into an `AggregatingMergeTree`, not as a counter table.
- **Entity lifecycles.** Milestone times per business entity (task ready → start → complete, receipt booked → arrived → pallets received) come from data the platform already holds — CDC replica history and the typed event tables — expressed as ClickHouse views, not re-derived by a rule engine.

Net: two fewer containers, no per-event Postgres writes, `ct_data` reduced to Postgres-targeted feed tables, and every derived number reproducible from the audit log.

## Non-goals

- Changing how `ct-writer` builds `<type>_raw` / `<type>_current` or how the CDC replica writers work.
- A general expression language for filters. The `filter` field becomes a small, validated ClickHouse predicate; nothing more.
- Building lifecycle views for every conceivable entity now. Two are specified as the pattern; others follow when someone needs them.
- Touching Atlas card bindings (one card binds a metric today, `total_demand`, which stays valid).

## What exists (measured 2026-09-13)

### `ct-accumulator`

Consumes `ct.events`; for each matching accumulator, `INSERT … ON CONFLICT DO UPDATE` on `ct_data.accumulator_values` keyed by `(accumulator_id, group_key JSONB)` with `value = value + x` (SUM/COUNT/AVG), `LEAST`/`GREATEST` (MIN/MAX), replace (LAST), or a JSONB array for DISTINCT.

- **Nothing reads the table.** `GET /values` — the only consumer of accumulator semantics, and what Atlas cards call — compiles the accumulator *definition* into ClickHouse SQL over `ct_events.<type>_raw FINAL` with a time window, buckets and optional `group_by`, then evaluates the metric formula on the results. `accumulator_values` is a stranded write path: 11 rows, last written 27 June, dimensions mostly `null`.
- Even if read, it is the wrong shape: all-time totals with no time window; `MIN`/`MAX`/`DISTINCT` can never decrease; `filter` is loaded and never applied; every redelivered event double-counts.

### `ct-entity`

Consumes `ct.events`; for each tracker binding, composes an entity key from event fields and applies column rules — `set`, `set_first`, `increment`, `max`, `min` — to a JSONB row in `ct_data.entities` under `SELECT … FOR UPDATE`. In warehouse terms it is an **accumulating snapshot** built from the stream.

- One row, a test order from 5 May. No UI reads `GET /entities` (`ct_config` edits tracker definitions; `ct_ui` never calls the endpoint).
- The tracker model declares `lifecycle_events`, `timing_metrics` (e.g. dwell time received → shipped) and `output_event_type`; the service implements none of them — only column rules run.
- Three trackers exist, all test data: `Pallet Tracker`, `smoke_order_composite`, `Planned Receipt`.

### The measure layer around them

- **Accumulators (4):** `pick_qty` (SUM of `Pick Qty` from *Perform a Pick*, grouped by Assignment/Section/Pick Date/Warehouse/Company), `pick_qty_section`, `whse_demand` (SUM of `accepted_qty` from *Shipment Line* by Ship Date/Warehouse), `smoke_pick_count` (COUNT). Two carry `filter = "event_type == 'pick'"`, which is applied nowhere and would not compile against `_raw` (no `event_type` column).
- **Metrics (6):** `total_demand`, `smoke_picks`, `s4_picks_validated` are valid. `cost_per_delivery`, `health_score`, `exception_rate` reference accumulators that do not exist (`total_deliveries`, `total_cost`, `late_pct`, `exception_count`) and use `IF()` / `CLAMP()`, which `formula.py` rejects — all three return HTTP 500 today.
- **Event tables:** six event types with `_raw` tables (`ReplacingMergeTree(ingested_at)` on `event_id`), one `_current` (*Perform a Pick* by Assignment). All empty locally so far.
- **ClickHouse 26.9.1** — a refreshable materialized view over a `ReplacingMergeTree … FINAL` source was verified on the running instance and collapsed a duplicated event correctly.

## Architecture

```
before                                              after
ct.events ─► ct-accumulator ─► ct_data.accumulator_values   (unread)
ct.events ─► ct-entity      ─► ct_data.entities             (unread)
GET /values ─► ClickHouse <type>_raw FINAL ─► formula        GET /values ─► <type>_raw FINAL (default)
                                                                         └► measure_<id> AggregatingMergeTree   (optional, refreshable MV)
                                                             lifecycle views ─► ct_master.v_task_cycle_times
                                                                              ct_events.v_pr_lifecycle
ct_data: accumulator_values, entities, feed tables           ct_data: feed tables only
```

## Design decisions

### 1. Retire `ct-accumulator`; keep `accumulators` as **measure** definitions

The definition — aggregate type, event sources with a field, group-by dimensions — is exactly what `/values` needs and what the Atlas bind dialog reads for its group-by options. It stays, API path and ids unchanged; the Config UI label becomes **Measures** (decision D3). The container, the `ct_accumulator/` source tree and `ct_data.accumulator_values` go.

### 2. Query-time aggregation stays the default; pre-aggregation is an optimisation with one correct mechanism

`/values` against `_raw FINAL` is exact and windowable, and at current volumes it is fast. When a card is slow, the ClickHouse-idiomatic answer is a **refreshable materialized view** into an **`AggregatingMergeTree`**:

```sql
CREATE TABLE ct_events.measure_pick_qty (
  bucket     DateTime,
  assignment Nullable(String), section Nullable(String), pick_date Nullable(String),
  warehouse  Nullable(String), company Nullable(String),
  s AggregateFunction(sum, Float64), c AggregateFunction(count)
) ENGINE = AggregatingMergeTree ORDER BY (bucket, assignment, section, pick_date, warehouse, company)
SETTINGS allow_nullable_key = 1;

CREATE MATERIALIZED VIEW ct_events.measure_pick_qty_mv REFRESH EVERY 1 MINUTE TO ct_events.measure_pick_qty AS
SELECT toStartOfHour(timestamp) AS bucket, assignment, section, pick_date, warehouse, company,
       sumState(pick_qty) AS s, countState() AS c
FROM ct_events.perform_a_pick_raw FINAL
GROUP BY ALL;
```

Why refreshable and not an ordinary MV: an ordinary MV fires per insert *before* `ReplacingMergeTree` dedup, and `ct-writer` inserts without a deduplication token, so at-least-once redelivery would double-count. A refreshable view rebuilds from `FINAL` every minute and is immune. **A `ReplacingMergeTree` is not the tool for this**: it keeps the latest row per key — right for `<table>_current`, wrong for aggregates, where it would just re-create the counter-table anti-pattern.

Ownership: `ct-writer` already reconciles event types every 30 s and owns all `ct_events` DDL; it gains a measures reconcile that ensures `measure_<id>` + MV for accumulators flagged `preaggregate = true`. `sql.py` reads the rollup when both window and bucket are hour-aligned, `_raw` otherwise. This is **Phase 4, optional, triggered by measured latency** (decision D4).

### 3. `filter` becomes a real, validated ClickHouse predicate

Stored as written, validated on save by a strict grammar — `field (= | != | < | <= | > | >= | IN (...)) literal`, `AND`, `OR`, `NOT`, parentheses; identifiers must be slugged field names present in **every** event source's field list — and appended to each per-source `WHERE` in `sql.py`. Anything else is rejected with a 422. The two existing `event_type == 'pick'` values are meaningless (the source already selects the type) and are cleared by the migration.

### 4. Formula functions and the stale metrics

`formula.py` gains a whitelist of pure functions — `IF(cond, a, b)`, `CLAMP(x, lo, hi)`, `MIN`, `MAX`, `ABS` — with comparison operators inside `IF`. Cheap, safe (still an AST whitelist), and health-score style metrics need it. The three metrics that reference non-existent accumulators are **deleted** (decision D1): no card binds them and the accumulators they want were never defined. Recreating them properly is a configuration task for when the events exist.

### 5. Retire `ct-entity` and the entity-tracker feature entirely

Service, container, `ct_entity/`, `GET /entities`, the `Entity` / `EntityState` / `EntityTracker` models, schemas and routes, and the Config UI pages and sidebar entry (decision D2). Runtime tables `ct_data.entities`, `ct_config.entities`, `ct_config.entity_states`, `ct_config.entity_trackers` are dropped after a backup. Nothing consumes any of it, and the two capabilities it promised are better served elsewhere:

- **Current state of a source entity** — that is `ct_master.<table>_current`, straight from the system of record via CDC, exact and complete. Re-deriving `last_status` from business events through a rule DSL is a lossy copy.
- **Timing between milestones** — an aggregate over history, not a row update. See decision 6.

The one case a stream-built snapshot uniquely serves — a composite entity with no source table — is still an aggregate query over `_raw` keyed on the composite key, and reappears in decision 6 as the PR lifecycle view.

### 6. Entity lifecycles as ClickHouse views, versioned in the repo

`clickhouse/views/*.sql`, applied idempotently (`CREATE OR REPLACE VIEW`) by `scripts/ch_apply_views.sh`. Two starters set the pattern:

**Task cycle times** — no event stitching needed; `SCWT_TASK` carries its own milestone columns:

```sql
CREATE OR REPLACE VIEW ct_master.v_task_cycle_times AS
SELECT cpy_cd, task_facl, task_whse, task_id, task_type, task_status, employee_code,
       toDateTime(concat(toString(ready_date), ' ', ready_time))       AS ready_at,
       toDateTime(concat(toString(start_date), ' ', start_time))       AS started_at,
       toDateTime(concat(toString(complete_date), ' ', complete_time)) AS completed_at,
       dateDiff('second', ready_at, started_at)     AS wait_seconds,
       dateDiff('second', started_at, completed_at) AS work_seconds,
       dateDiff('second', ready_at, completed_at)   AS cycle_seconds
FROM ct_master.v_scwt_task
WHERE complete_date > toDate('1970-01-01');           -- excludes the clamped sentinel dates
```

**Planned-receipt lifecycle** — a composite entity across three event types (the `Planned Receipt` tracker's intent):

```sql
CREATE OR REPLACE VIEW ct_events.v_pr_lifecycle AS
WITH booked AS (
  SELECT cpy_cd, warehouse, pr, min(timestamp) AS booked_at, anyLast(schd_date_time) AS scheduled_for
  FROM ct_events.pr_booked_raw FINAL GROUP BY cpy_cd, warehouse, pr),
arrived AS (
  SELECT cpy_cd, whse AS warehouse, pr, min(timestamp) AS arrived_at
  FROM ct_events.pr_arrived_raw FINAL GROUP BY cpy_cd, whse, pr),
received AS (
  SELECT cpy_cd, whse AS warehouse, pr, min(timestamp) AS first_pallet_at, max(timestamp) AS last_pallet_at,
         uniqExact(pallet_id) AS pallets_received
  FROM ct_events.pallet_received_raw FINAL GROUP BY cpy_cd, whse, pr)
SELECT b.cpy_cd, b.warehouse, b.pr, b.booked_at, b.scheduled_for, a.arrived_at,
       r.first_pallet_at, r.last_pallet_at, r.pallets_received,
       dateDiff('minute', b.booked_at, a.arrived_at)      AS booked_to_arrived_min,
       dateDiff('minute', a.arrived_at, r.last_pallet_at) AS dock_to_last_pallet_min
FROM booked b
LEFT JOIN arrived  a USING (cpy_cd, warehouse, pr)
LEFT JOIN received r USING (cpy_cd, warehouse, pr);
```

Both are plain views: correct by construction, zero moving parts, replayable. If one becomes hot, the same `SELECT` becomes a refreshable MV into an `AggregatingMergeTree` keyed by the entity — the identical mechanism as decision 2. Field names (`whse` vs `warehouse`, `PR` vs `pr`) are as the event types define them today; `ct-writer` slugs them to lowercase columns.

### 7. What `ct_data` is afterwards

Only Postgres-targeted batch feed tables (none exist locally yet). The database stays so `ct-batch`'s Postgres sink keeps working; nothing else writes it. The Azure move gets simpler by two services and two runtime tables.

### 8. One clean removal, not a deprecation period

There are no consumers to migrate, one test row of entity data, and eleven rows of accumulator data. Removing the code, tables and UI in one change is less risk than carrying a deprecated path.

## Guarantees and failure modes

| Change | Risk | Mitigation |
|---|---|---|
| Stop `ct-accumulator` / `ct-entity` | None to serving: nothing reads their tables | `scripts/pg_backup.sh` before dropping tables |
| Delete three broken metrics | A card bound to them would blank | Verified: 15 cards unbound, 1 bound to `total_demand` |
| `filter` validation | An existing filter fails validation | Migration clears the two known-invalid values; UI shows the 422 message |
| Formula functions | Parser regression | Existing `test_metric_formula.py` extended; every existing formula still evaluates |
| Lifecycle views | `v_scwt_task` column names | Views created by a script that fails loudly; verified against the pilot replica |
| Pre-aggregation (Phase 4) | Double counting | Refreshable MV from `FINAL` only; never an insert-triggered MV |

## Testing

- `ct_api/tests/test_metric_formula.py`: functions, nesting, rejection of anything outside the whitelist.
- New `ct_api/tests/test_filter_predicate.py`: grammar accept/reject, identifier validation against sources, SQL compilation.
- `ct_api/tests/test_values.py`: filter appears in `WHERE`; existing behaviour unchanged with empty filter.
- Existing suites unchanged and green (`ct_batch`, `ct_replica_writer`, `ct_csnx`).
- Views: `scripts/ch_apply_views.sh` then `SELECT count() FROM ct_master.v_task_cycle_times` > 0 and `wait_seconds >= 0` for completed tasks.

## Decisions for the owner (Phase 0)

1. **D1** Delete `cost_per_delivery`, `health_score`, `exception_rate` (default) — or keep and define the measures they need.
2. **D2** Remove the entity-tracker feature entirely — config tables, API, UI (default) — or keep the config UI as a definition surface for lifecycle views.
3. **D3** Rename the Config UI section "Accumulators" → "Measures" (default yes; API unchanged).
4. **D4** Pre-aggregation deferred until a card is measurably slow (default) — or build `measure_pick_qty` now as the reference implementation.

## Alternatives considered

- **Move `accumulator_values` to a `ReplacingMergeTree`.** Rejected: RMT is latest-state-per-key; aggregates need `Summing`/`AggregatingMergeTree`, and a counter table in any engine reproduces the row-update anti-pattern and the double-count bug.
- **Insert-triggered MVs for pre-aggregation.** Rejected until inserts are exactly-once: they fire before RMT dedup.
- **Keep `ct-entity` for composite entities.** Rejected: the same result is one `GROUP BY` over `_raw` (decision 6) with no service, no locks, and full replayability.
- **Deprecate rather than remove.** Rejected: no consumers, no data of value; a dormant path is a maintenance cost with no payoff.
