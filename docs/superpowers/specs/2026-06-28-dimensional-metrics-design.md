# Dimensional metrics + live line/bar/donut cards (Slice 5) — design

> Status: **approved design, ready for implementation planning.**
> Builds on Slice 3 (the `/values` endpoint + `KpiCardLive`) and Slice 4 (the
> binding editor + `metric_binding`). Makes three of the four "rendering coming
> soon" card types live.

## 1. Goal

Make **line**, **bar**, and **donut** cards render real metric data:
- **line** — a metric over time (a trend), reusing the per-bucket series the
  `/values` endpoint already computes.
- **bar** / **donut** — a metric grouped by one dimension (e.g. picks by
  warehouse), via a new `group_by` path.

Additive: `kpi` cards and the rest of the pipeline are unchanged; bound `table`
cards keep the "coming soon" state until a later slice.

## 2. Two capabilities, one endpoint

`GET /api/v1/values` gains an optional `group_by` query param and returns one of
two mutually exclusive payloads (so a bar request doesn't pay for the
scalar/series computation, and vice-versa):

### 2a. Series/scalar mode (no `group_by`)
As today — `value`, `delta`, `delta_label`, `spark` — **plus** a new
`bucket_labels: list[str]` (ISO start time of each bucket, aligned 1:1 with
`spark`). Serves **kpi** (value/delta/spark) and **line** (bucket_labels + spark).

```
GET /api/v1/values?metric=picks_per_hr&window=24h&bucket=1h
→ { metric, display_name, unit, value, delta, delta_label,
    spark:[...], bucket_labels:[...] }   # len(spark) == len(bucket_labels)
```

### 2b. Grouped mode (`group_by=<field>`)
Returns `groups: { labels: list[str], values: list[float] }` instead of the
scalar/series block. Serves **bar** and **donut**.

```
GET /api/v1/values?metric=picks&window=24h&bucket=1h&group_by=warehouse
→ { metric, display_name, unit, groups: { labels:[...], values:[...] } }
```

`window`/`bucket` are still required and validated (422) even in grouped mode
(the time window bounds the rows; `bucket` is currently unused by grouped mode
but kept required for a uniform contract).

## 3. Backend (`ct_api`)

### 3a. Grouped SQL builder (`app/metrics/sql.py`)
New pure builder mirroring the existing ones:

`build_grouped_sql(acc_type, event_sources, database, start, end, group_by) -> (sql, params)`

```sql
SELECT <slug(group_by)> AS g, <agg> AS v
FROM (
    <union of sources: each "SELECT <col|nothing> AS val, <slug(group_by)>, timestamp
     FROM <db>.<slug(event_type)>_raw FINAL WHERE timestamp in window">
)
GROUP BY g
ORDER BY v DESC
LIMIT 12
```

- `<agg>` is the same `_agg_expr(acc_type)` used elsewhere (`count()`, `sum(val)`,
  …). For COUNT, the inner select omits `val` (as today) but still selects the
  group column.
- The group column is `slug(group_by)`; injection-safe (slugged identifier).
- `LIMIT 12` (top-12 by value desc); no "Other" bucket this slice.
- `params = {"start", "end"}`.

### 3b. `/values` endpoint (`app/api/routes/values.py`)
- Add optional query param `group_by: str | None = None`.
- **Grouped mode** (`group_by` set): for each accumulator referenced by the
  metric formula, run `build_grouped_sql` → `{category: value}`. Then for each
  category present across the accumulators, evaluate the metric formula (the same
  per-key evaluation already used for the per-bucket `spark`, keyed by category
  instead of time bucket). Drop categories whose formula result is `null`
  (e.g. divide-by-zero). Sort the surviving categories by value desc, take the
  top 12, and return `groups: {labels, values}`.
- **Series/scalar mode** (no `group_by`): as today, additionally returning
  `bucket_labels` — the aligned bucket start times from the series query (the
  builder already groups by bucket; the endpoint currently keeps only the
  values, so this returns the bucket key column too, ISO-formatted).
- **Validation:** an empty/blank `group_by` → **422** up front. Field-existence is
  NOT resolved server-side this slice (no event-type lookup in the endpoint); the
  UI dimension dropdown restricts users to valid fields, so in normal use the
  column always exists. If a non-existent column is requested anyway, the
  ClickHouse query fails and is surfaced through the existing catch-all → **503**
  with the error message (shown on the card's error state). Server-side
  field-existence validation is a later refinement.

### 3c. Binding schema (`app/schemas/atlas.py`)
`MetricBinding` gains `group_by: str | None = None` (the dimension; set only for
bar/donut bindings). JSON column, no migration. Round-trips through the existing
`PATCH /cards/{id}` path.

## 4. UI (`ct_ui`)

### 4a. Types + hook
- `types/card.ts`: `MetricBinding` gains `group_by?: string`. `MetricValue` gains
  `bucket_labels?: string[]` and `groups?: { labels: string[]; values: number[] }`.
- `hooks/useMetrics.ts` / `api/metrics.ts`: `getMetricValue(binding)` passes
  `group_by` through to the query string (when present) and the query key.

### 4b. Three live wrappers (`components/cards/`)
Each mirrors `KpiCardLive` (calls `useMetricValue(binding)`, loading/error
states), mapping the response to the card's existing data shape via a small pure
mapper in `lib/metricCard.ts`:
- **`LineCardLive`** → `LineData { labels: mv.bucket_labels ?? [], series: [{ name:
  mv.display_name, values: mv.spark ?? [], accent: true }] }`.
- **`BarCardLive`** → `BarData { labels: mv.groups?.labels ?? [], values:
  mv.groups?.values ?? [] }`.
- **`DonutCardLive`** → `DonutData { segments: (mv.groups?.labels ?? []).map((l, i)
  => ({ name: l, value: mv.groups!.values[i] })) }`.

Pure mappers (`metricValueToLine`, `metricValueToBar`, `metricValueToDonut`) are
unit-tested; the wrappers are thin.

### 4c. `CardBody` routing
Bound cards route by type: `kpi`→`KpiCardLive`, `line`→`LineCardLive`,
`bar`→`BarCardLive`, `donut`→`DonutCardLive`, `table`→`CardComingSoon` (still).
Unbound → static. (Replaces the blanket `type !== 'kpi'` coming-soon guard with a
per-type check; only `table` falls through to coming-soon when bound.)

### 4d. Dialog dimension picker (`BindMetricDialog` + container)
- When `card.type` is `bar` or `donut`, show a required **Group by** dropdown;
  hide it for `kpi`/`line` (and omit `group_by` from the binding).
- Options are resolved from the selected metric: `formula` → accumulator ids →
  `event_sources` → event types → their fields (intersection across the metric's
  source event types). The dialog computes this as the metric selection changes
  (including inline-created metrics).
- The **container** (`BindMetricDialogContainer`) fetches `GET /event-types` and
  passes an `eventTypeFields: Record<string, string[]>` map (event_type → field
  names) to the dialog. (`useEventTypes` hook added.)
- Connect is disabled for bar/donut until a dimension is chosen. If the selected
  metric has no groupable fields, the dropdown shows "No groupable fields" and
  Connect stays disabled.
- The submitted binding includes `group_by` only for bar/donut.

## 5. Data flow

```
Connect dialog (bar/donut shows Group by, resolved from metric's event-type fields)
  → PATCH /cards/{id} { title, metric_binding:{..., group_by} }
  → boards refetch → CardBody routes by type:
       line  → LineCardLive  → /values (series)  → LineData
       bar   → BarCardLive   → /values?group_by= → BarData
       donut → DonutCardLive → /values?group_by= → DonutData
```

## 6. Error handling

- `group_by` field not a real column → ClickHouse query fails → 503 with the
  error message on the card's error state (the UI dropdown prevents this in normal
  use; empty `group_by` is rejected up front with 422).
- Metric with no groupable fields → dimension dropdown shows "No groupable
  fields"; Connect disabled (can't create an unrenderable bar/donut binding).
- Division-by-zero for a group → that category dropped from `groups`.
- Empty result set (no rows in window) → `groups` empty / `spark` zeros; cards
  render empty gracefully.
- Live value errors → existing wrapper error state.

## 7. Out of scope (later slices)

- **table** cards (grouped rows × multiple measures).
- Composite (multi-field) grouping.
- Configurable top-N / an "Other" bucket for the long tail.
- Grouped *and* time-bucketed views (small multiples / stacked series).
- Editing a metric definition from the dashboard.

## 8. Testing

**ct_api**
- `build_grouped_sql`: group column = `slug(group_by)`, correct `_agg_expr`,
  `GROUP BY g ORDER BY v DESC LIMIT 12`, multi-source `UNION ALL`, COUNT omits
  `val` but keeps the group column.
- Grouped endpoint (fake CH client): per-category formula eval (incl. a ratio
  metric across two accumulators), top-N ordering, null-category drop; returns
  `groups:{labels,values}`.
- Series mode returns `bucket_labels` aligned 1:1 with `spark`.
- `group_by` empty string → 422; a value-mode request (no `group_by`) still
  returns the scalar/series shape.
- `MetricBinding` round-trips `group_by`.

**ct_ui**
- `metricValueToLine` / `metricValueToBar` / `metricValueToDonut` map their
  response shapes correctly (incl. empty/missing groups).
- `useMetricValue` includes `group_by` in the request and query key when present.
- `CardBody` routes bound line→LineCardLive, bar→BarCardLive, donut→DonutCardLive,
  table→CardComingSoon, kpi→KpiCardLive; unbound → static.
- `BindMetricDialog` shows the Group by picker only for bar/donut, populates it
  from the selected metric's resolved fields, and disables Connect until a
  dimension is chosen; hides it for kpi/line.
