# Metrics serving layer + first live card (Slice 3) — design

> Status: **approved design, ready for implementation planning.**
> Parent proposal: `docs/scaling-per-event-type.md` (the per-event-type tables this builds on).
> Builds on Slice 1 (router + `*_raw` tables) and Slice 2 (`*_current` + MVs):
> the per-type `<slug>_raw` tables already exist and carry live data.

## 1. Goal

Make a KPI card in `ct_ui` display a **real, live number** computed from
ClickHouse `_raw`, defined by a **user-editable metric formula over
accumulators**. This fills the missing middle of the system: the *definitions*
(`accumulators`, `metrics`, dashboard cards) already exist, but nothing
*evaluates* a metric or *serves* its value to a card.

This is the smallest end-to-end vertical slice. It is additive: it only *reads*
existing config and ClickHouse data; no existing service, table, or card behavior
changes.

## 2. Where we are today (verified)

- **`metrics` table exists** (`ct_api/app/models/metric.py`): `id, display_name,
  description, formula, unit, thresholds, tags, benchmarks`. `formula` is stored
  text that **nothing evaluates**.
- **`accumulators` table exists** (`ct_api/app/models/accumulator.py`): `type`
  (COUNT/SUM/AVG/MIN/MAX/LAST/RATE/DISTINCT), `event_sources` (`[{event_type,
  field}]`), `filter`, `group_by`.
- **`accumulator_values`** is *written* by `ct-accumulator` to Cloud SQL
  `ct_data`, but **nothing reads it** — not `ct_batch`, not `ct_ui`, no endpoint.
- **`ct_ui` cards** (`kpi/line/bar/donut/table/form`) get their data as embedded
  **dummy JSON** on each card via `atlasApi`. There is no path from a
  metric/accumulator value to a card.
- **`<slug>_raw`** ClickHouse tables (Slice 1/2) carry live, deduplicated event
  data (`ReplacingMergeTree(ingested_at)` on `event_id`).

## 3. Conceptual model (the "building blocks" vision)

This is a **semantic (metrics) layer**, the pattern dbt's Semantic Layer /
Cube.js / LookML formalize:

- **Accumulators = measures** — base aggregations (sum, count, distinct, …) over
  a grain. The reusable building blocks.
- **Metrics / KPIs = derived metrics** — user-defined formulas composing
  accumulators (e.g. `picks_per_hr = picks_completed / labor_hours`).
- **Cards = presentation** — bind to a metric and render its value.

The key principle carried into the design: **separate the definition from the
computation.** The accumulator/metric *definitions* stay in `ct_config`
(user-editable). *Where the number is produced* is an implementation detail
underneath the named building block — and this slice produces it query-time from
the deduplicated `_raw` log.

## 4. Scope decisions (approved)

| Decision | Choice |
|---|---|
| Slice boundary | **Serving layer + ONE real KPI card** end-to-end; other card types and the accumulator migration are later slices |
| Compute model | **Query-time over `_raw`** (`SELECT … FINAL … GROUP BY`); no new ClickHouse objects. `_agg` precompute is a later slice |
| API home | **`ct-api`** — a new `/values` endpoint; co-located with the definitions it reads |
| KPI completeness | **Full** — `value` + `delta` + `spark`, all real, time-bucketed |
| `ct-accumulator` / `accumulator_values` | **Untouched** this slice (no migration, no removal) |

## 5. Architecture & data flow (read path)

```
ct_ui KpiCardLive container
   │  GET /api/v1/values?metric=<id>&window=24h&bucket=1h
   ▼
ct-api  /values endpoint
   ├─ load Metric(formula, unit) + referenced Accumulators   ← Cloud SQL (existing config)
   ├─ for each accumulator: build SQL, query ClickHouse _raw FINAL  ← ClickHouse client (NEW in ct-api)
   └─ evaluate formula → { value, delta, spark[] }
   ▼
KpiData → KpiCard renders real value / delta / sparkline
```

Three new pieces in `ct-api`:
1. a **ClickHouse client** (`clickhouse-connect`, sync, called via
   `asyncio.to_thread` so it doesn't block the async event loop);
2. a **metric-evaluation engine** (pure, unit-testable);
3. the **`/values` endpoint** wiring config + client + engine.

Definitions and the config DB are only read, never modified.

## 6. The values contract

```
GET /api/v1/values?metric=picks_per_hr&window=24h&bucket=1h

200 → {
  "metric": "picks_per_hr",
  "unit": "/hr",
  "value": 142.0,                 // formula over the current window
  "delta": 8.3,                   // % change vs the previous equal-length window
  "delta_label": "vs prev 24h",
  "spark": [120, 131, …, 142]     // length = window / bucket  (24 here)
}
```

### 6a. Query parameters
- `metric` (required) — a `Metric.id`. Unknown → **404**.
- `window` (required) — duration string, e.g. `24h`, `7d`. Unparseable → **422**.
- `bucket` (required) — duration string, e.g. `1h`, `1d`. Unparseable → **422**.
  `window` must be an integer multiple of `bucket`; otherwise → **422**.

### 6b. Window / delta / spark semantics
All computed on the event `timestamp` column in `_raw`:
- **value** — the metric formula evaluated over `[now − window, now]`.
- **delta** — percent change of the formula's value this window vs. the
  immediately prior window of the same length:
  `(value_current − value_prev) / value_prev × 100`. If `value_prev` is `0`/null,
  `delta` is `null`.
- **spark** — the formula evaluated per bucket across the current window
  (`window / bucket` points, ordered oldest→newest).

To stay correct for **all** aggregate types (summing sparkline buckets to get an
AVG/DISTINCT total is wrong), each referenced accumulator is queried three ways
per request: current-window total, previous-window total, and the bucketed
series. A handful of small queries per request — acceptable at one-KPI scale; the
`_agg` precompute optimization is deferred.

## 7. Evaluation engine

Two pure modules, both reusing the existing `slug()` rule
(`re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")`) so `event_type →
<slug>_raw` and `field → column` line up with the writer/router.

### 7a. Accumulator → ClickHouse SQL (`app/metrics/sql.py`)

Each accumulator compiles to one aggregate over its source type's `_raw` table,
deduped with `FINAL`, time-filtered, optionally bucketed:

| Accumulator type | ClickHouse aggregate |
|---|---|
| COUNT | `count()` |
| SUM | `sum(<field>)` |
| AVG | `avg(<field>)` |
| MIN / MAX | `min(<field>)` / `max(<field>)` |
| LAST | `argMax(<field>, timestamp)` |
| DISTINCT | `uniqExact(<field>)` |

```sql
-- current-window total (single source):
SELECT sum(pick_qty) AS v
FROM ct_events.perform_a_pick_raw FINAL
WHERE timestamp >= {win_start} AND timestamp < {win_end}

-- bucketed series (for spark) adds:
  toStartOfInterval(timestamp, INTERVAL 1 HOUR) AS bucket
  … GROUP BY bucket ORDER BY bucket
```

Slice-1 scope of the builder:
- **`group_by` is empty** — KPIs are single scalars. Dimensional metrics are a
  later slice.
- **Multiple `event_sources`** → `UNION ALL` of per-type subqueries, then
  aggregate over the union.
- **`field` must be a promoted typed column** on `_raw`. The JSON-`data` fallback
  (`JSONExtract`) is deferred. A `field` that is not a column → clear error
  naming the field/column.
- **`filter` and `RATE` are NOT enforced** this slice (the existing Postgres
  accumulator path does not apply `filter` either; the demo metric needs
  neither). Listed in §11.

Empty bucket handling: ClickHouse returns no row for a bucket with no events; the
builder/engine fills missing buckets with `0` (COUNT/SUM) or `null`
(AVG/MIN/MAX/LAST/DISTINCT) so `spark` always has `window / bucket` entries.

### 7b. Formula evaluation (`app/metrics/formula.py`)

`Metric.formula` is arithmetic over accumulator ids, e.g.
`picks_completed / labor_hours`. Parse with Python's `ast` in **eval mode** and
walk a **whitelist** of node types only:

- `ast.Expression`, `ast.BinOp` with `Add|Sub|Mult|Div`, `ast.UnaryOp` with
  `USub`, `ast.Constant` (numbers only), `ast.Name`.
- Every `ast.Name` must resolve to a referenced accumulator id; unknown name →
  config error.
- Any other node type (calls, attributes, subscripts, comprehensions, strings) →
  **rejected**. Raw strings are never `eval()`'d.

`referenced_accumulator_ids(formula)` extracts the `Name` nodes so the endpoint
knows which accumulators to query. `evaluate(formula, values: dict[str, float])`
computes:
- **value** — over each accumulator's current-window total
- **spark[i]** — over each accumulator's bucket-`i` value
- **delta** — from value_current and value_prev (§6b)
- **division by zero** → that result is `null`; the card shows "–".

## 8. ct-api module layout & config

- `app/metrics/sql.py` — accumulator→SQL builder + window/bucket math (pure)
- `app/metrics/formula.py` — safe parser + evaluator (pure)
- `app/clickhouse.py` — thin `clickhouse-connect` client wrapper (sync; the
  endpoint calls it via `asyncio.to_thread`)
- `app/api/routes/values.py` — the `/values` endpoint; registered in the API
  router alongside `metrics`/`accumulators`
- `requirements.txt` — add `clickhouse-connect`
- ClickHouse connection via env (mirroring `ct-writer`/`ct-event-store`):
  `CLICKHOUSE_HOST`, `CLICKHOUSE_PORT`, `CLICKHOUSE_USER`, `CLICKHOUSE_PASSWORD`,
  `CLICKHOUSE_DATABASE` (`ct_events`), `CLICKHOUSE_SECURE`. Add these to the
  `ct-api` service block in `docker-compose.yml`, hardcoded to the local
  `clickhouse` service (so `.env` cloud values can't override), matching the
  pattern already used by `ct-writer`.

## 9. UI wiring (`ct_ui`)

Presentational cards stay untouched — `KpiCard` still takes a `KpiData`.

- **Binding:** add optional `metricBinding?: { metricId: string; window: string;
  bucket: string }` to the `Card` type (`src/types/card.ts`). When present, the
  card sources data live; when absent it renders its embedded dummy `data`
  exactly as today (every other card unaffected).
- **API client:** add `getMetricValue(binding)` to the UI api layer calling
  `GET /api/v1/values`.
- **Hook:** `useMetricValue(binding)` — a TanStack Query hook with a
  `staleTime`/refetch interval for near-real-time refresh.
- **Container:** `KpiCardLive` calls the hook, maps the response → `KpiData`,
  renders `<KpiCard>`. Loading → skeleton; error → the card's error state.
  `SortableCard`/`CardBody` choose `KpiCardLive` when a `metricBinding` is
  present, else the existing static `KpiCard`. Response → `KpiData` mapping:
  - `value` ← `value` (formatted to string), `unit` ← `unit`
  - `delta` ← `delta` (null → `0`), `deltaLabel` ← `delta_label`, `spark` ← `spark`
  - `good` — not on the `Metric` model; slice-1 default `'up'` (higher is
    better). A per-metric direction is deferred (it would be a `Metric` field in
    a later slice).
  - `foot` ← the metric's `display_name`.
- **Seed:** one KPI card on a board bound to a real seeded metric over an
  existing `_raw` table with live data (e.g. a pick-count / throughput metric on
  `perform_a_pick_raw`). This is the end-to-end proof. The seeded `Metric` +
  `Accumulator` rows are added via the existing config API / seed path.

## 10. Error handling

- Unknown `metric` → **404**.
- Unparseable `window`/`bucket`, or `window` not a multiple of `bucket` → **422**.
- Formula references a non-existent accumulator id → **500** with a clear
  config-error message (a misconfiguration, surfaced, not swallowed).
- Referenced `field` is not a promoted column on `_raw` → clear error naming the
  field/column.
- ClickHouse unreachable → **503**; the card renders its error state.
- Division by zero / null `value_prev` → `null` in the response; card shows "–".

## 11. Out of scope (future slices)

- Precomputed `_agg` (`AggregatingMergeTree`) for serving performance.
- `group_by` / dimensional metrics → line/bar/donut/table cards.
- JSON-`data` field fallback via `JSONExtract`.
- `filter` enforcement and `RATE` accumulator semantics.
- Threshold/benchmark (RAG) evaluation and coloring.
- An in-UI editor to bind a card to a metric (this slice seeds the binding).
- Retiring `ct-accumulator` / `accumulator_values`.
- Auth / caching / rate-limiting of `/values`.

## 12. Testing

**ct_api (pure + endpoint, mocked CH client)**
- `formula.py`: valid arithmetic evaluates correctly; rejects calls/attributes/
  unknown names; division-by-zero → null; `referenced_accumulator_ids` extracts
  the right ids.
- `sql.py`: each accumulator type → correct aggregate + `FINAL` + time predicate;
  bucketed variant adds `toStartOfInterval` + `GROUP BY`; multi-source →
  `UNION ALL`; window/bucket math → correct bucket count and current/previous
  ranges; empty-bucket fill.
- `/values`: with a fake CH client returning canned rows → correct
  `value`/`delta`/`spark`; 404 unknown metric; 422 bad params. Mirrors the
  existing ct-api test style (SQLite variant + stubbed externals).

**ct_config / ct_ui**
- `useMetricValue` maps a response → `KpiData`.
- `KpiCardLive` renders a real value and shows loading/error states.
- A card with `metricBinding` renders live; a card without one renders its dummy
  data. Existing `KpiCard` tests unchanged.
