# Beacon chart types for executive and manager boards

**Date:** 2026-10-16 · **Status:** requirement for Claude Code · **Repo:** `worldwidechainstores/control-tower-poc`

Save this file as `docs/superpowers/specs/2026-10-16-beacon-chart-types-design.md`. Read `CLAUDE.md` first. Write the plan to `docs/superpowers/plans/2026-10-16-beacon-chart-types.md` before changing code.

## Problem

Beacon has six card types: `kpi`, `line`, `bar`, `donut`, `table`, `form`. A review of dashboard practice on 16 Oct 2026 settled the chart types the executive and manager boards need. Four of them do not exist in Beacon and three existing ones are missing a target. Donuts are on the list to stop using.

Chart types the boards need, in order of use:

| # | Chart | Beacon today | Gap |
|---|---|---|---|
| 1 | KPI tile with sparkline and variance to target | `kpi` | No target. Badge shows change vs previous bucket only. |
| 2 | Line with target line | `line` | No target or budget series. No last-year series. |
| 3 | Bullet graph (actual vs target with bands) | none | New type. Replaces gauges. |
| 4 | Horizontal sorted bar | `bar` is vertical, unsorted | Add orientation, sort and a target line. |
| 5 | Heatmap (hour of day × day) | none | New type. |
| 6 | Stacked bar (3 to 5 segments) | none | New type. |
| 7 | Exception table (breached rows only) | `table` shows every row | Add a breached-only mode and a RAG column. |
| 8 | Waterfall (order cycle time) | none | New type. Query cards only. |
| – | Donut | `donut` | Stop offering it. Keep existing cards rendering. |

## Decisions

1. Keep hand-drawn SVG. No chart library. The new components follow `LineChart.tsx` and `BarChart.tsx`: `ResizeObserver` width, CSS variables for every colour, `yfmt` callback, hover tooltip, legend under the plot.
2. Every new chart type works through all three existing paths: a `metric_binding`, a `query_binding` (shaped by `ct_api/app/atlas/query_shapes.py`), and static `data`. `report_binding` stays table only.
3. A target is a property of the card binding, not of the chart. One `target` object on `MetricBinding` and one `target` field on `QueryShape` feed the KPI badge, the line target series, the bar target line and the bullet target tick.
4. Bands on a bullet come from the metric's existing `thresholds` (red / amber / green rules). Bands are drawn in three greys, not red-amber-green. Only the value bar and the KPI number carry the RAG colour. Reason: colour-blind readers, and red-green bands make every bullet look like an alarm.
5. Hide `donut` from the Add Card menu and from the assistant's `create_query_card` and metric card tools. Do not delete the component or migrate stored cards.
6. Each new card type has a Vitest test for the chart component, a pytest for its `shape_result` branch, and a seeded example card on the demo board.

## Target binding

Add to `MetricBinding` (`ct_ui/src/types/card.ts`, `ct_api/app/schemas/atlas.py`):

```ts
export type TargetSource =
  | { kind: 'metric'; metric_id: string }   // a budget or plan metric, same window, bucket, filters and board variables as the card
  | { kind: 'threshold' }                  // the number in the metric's green rule (e.g. ">= 95" -> 95)
  | { kind: 'value'; value: number }       // a fixed number
export interface MetricBinding {
  ...existing fields
  target?: TargetSource | null
  compare_last_year?: boolean              // ask GET /values for the same window one year earlier
}
```

`GET /values` changes:

- When `target.kind = 'metric'`, evaluate the target metric with the same `window`, `bucket`, `filters`, `as_of` and `board_filter` as the card metric and return it as `target: number | null` and `target_series: number[]` aligned to `bucket_labels`. Use the same tenant scope. A target metric the user cannot read returns `target: null`, not an error.
- When `target.kind = 'threshold'`, return the green rule's number as `target`. No series.
- When `target.kind = 'value'`, echo it as `target`. No series.
- When `compare_last_year` is true, return `series_ly: number[]` aligned to `bucket_labels` (today only `value_ly` and `delta_yoy` exist, for the KPI).
- Add `variance: number | null` = value − target, and `variance_pct`.

Add to `QueryShape`: `target?: string` (a numeric column holding the target per row) and `target_value?: number` (a fixed number). Add `rag?: string` (a column holding `red` / `amber` / `green`) for exception tables, and `column?: string` for the heatmap (below).

## Chart by chart

### 1. KPI tile with target

`KpiData` gains `target?: number | null`, `variance?: number | null`, `variancePct?: number | null`, `targetLabel?: string`.

Rules:

- With a target, the badge shows the variance to target (`+312` or `−4.2%` with the unit rule from `kpiDeltaSuffix`) and the footer right-hand text says `vs budget` or `vs target`. Without a target the card behaves as today (change vs previous bucket).
- Good or bad colour on the badge uses `good: 'up' | 'down'` as now.
- The sparkline stays. When `target_series` is present, draw it as a thin dashed grey line under the sparkline on the same scale.
- Keep the number at 34px. The badge is the only coloured element besides the RAG number.

### 2. Line with target and last year

`SeriesItem` gains `role?: 'actual' | 'target' | 'previous'`.

Rules:

- `target` role: dashed, `var(--gray-400)`, 1.6px, no area fill, legend label from the target metric's `display_name` or `Target`.
- `previous` role: solid, `var(--gray-300)`, 1.6px, legend `Last year`.
- The first `actual` series keeps the accent and area fill as now.
- `metricValueToLine` builds the target series from `target_series` and the last-year series from `series_ly`. The y-axis max includes every series.
- Query cards: `shape.target` names the target column and the server sets `role: 'target'` on that series.

### 3. Bullet graph (new type `bullet`)

```ts
export interface BulletRow {
  label: string; value: number; target?: number | null
  /** Band boundaries low to high, e.g. [80, 95] gives three bands. 0 to 2 entries. */
  bands?: number[]
  rag?: Rag | null
}
export interface BulletData {
  rows: BulletRow[]; unit: string; yfmt?: string
  /** Shared scale for every row. Default: 1.1 x the largest value or target. */
  max?: number
  lowerIsBetter?: boolean
}
```

Rendering (`charts/Bullet.tsx`, `cards/BulletCard.tsx`, `cards/BulletCardLive.tsx`):

- Horizontal only. One row per `BulletRow`, 28px tall, label left in 11px `var(--text-soft)`, value right in `tnum`.
- Bands: up to three background segments in `var(--gray-100)`, `var(--gray-200)`, `var(--gray-300)` from poor to good. With `lowerIsBetter`, reverse them.
- Value bar: 10px tall, centred, `var(--accent)`, or the RAG colour when `rag` is set.
- Target: a 2px vertical line in `var(--gray-900)`, 18px tall. Draw the target tick last so it is on top.
- All rows share one scale (`max`). A value past `max` is clipped and the number gets a `▸` suffix.
- Tooltip on hover: label, value, target, variance.

Metric binding: a `bullet` card with no `group_by` shows one row. With `group_by` it shows one row per group, from `groups.labels`, `groups.values`, `groups.rag`, and the target metric's groups matched by label. Bands come from `thresholds` parsed by `app/metrics/thresholds.py`: the numbers in the red and amber rules, sorted.

Query shape: label column = row label, first numeric column = value, `shape.target` column or `shape.target_value` = target. No bands unless `shape.bands` (two numbers) is set.

### 4. Horizontal sorted bar

`BarData` gains `horizontal?: boolean`, `sort?: 'desc' | 'asc' | 'none'`, `target?: number | null`, `rag?: (Rag | null)[]`.

Rules:

- Default for a metric bar card with `group_by`: `horizontal: true`, `sort: 'desc'`. Existing stored cards without these fields keep the vertical unsorted drawing, so nothing on a live board changes shape without a save.
- Horizontal: labels left, full text, no rotation, 24px per bar, card grows to fit up to 12 bars and then scrolls inside the card body.
- `target`: one vertical dashed line across all bars with a small label at the top.
- `rag`: per-bar colour when present. Otherwise every bar is `var(--accent)` and the `accent` index highlights one bar as today.
- Add `horizontal` and `sort` to the Bind Metric dialog as two controls. Add `sort` to `QueryShape`.

### 5. Heatmap (new type `heatmap`)

```ts
export interface HeatmapData {
  rows: string[]            // y labels, e.g. "06:00" .. "22:00"
  cols: string[]            // x labels, e.g. "Mon 12" .. "Sun 18"
  values: (number | null)[][]  // values[rowIdx][colIdx]; null = no data
  unit: string; yfmt?: string
  target?: number | null    // cells at or above target get a 1px dark border
  lowerIsBetter?: boolean
}
```

Rendering (`charts/Heatmap.tsx`):

- Cells 100% width ÷ cols, 22px tall. Colour is a single-hue ramp from `var(--accent)` at 8% opacity to 100%. Null cells are `var(--gray-100)` with a diagonal hatch.
- Row labels left (mono 10px), column labels on top. Column labels thin out past 14 columns like `sparse` on the line chart.
- Hover tooltip: row, column, value.
- Legend: a 5-step ramp with min and max numbers under the plot.

Metric binding: the card asks for `bucket = '1h'` and a window of whole days (`7d` default). The client pivots `bucket_labels` and `spark` into hour rows × day columns using `bucketLabels()` parts. A `group_by` is refused for this type (422 from the API, greyed in the dialog): the two axes are time.

Query shape: `shape.label` = row column, `shape.column` = column column, first other numeric column = value. Rows and columns are ordered by first appearance; the SQL's `ORDER BY` decides.

### 6. Stacked bar (new type `stacked_bar`)

```ts
export interface StackedBarData {
  labels: string[]                         // x: time buckets or categories
  series: { name: string; values: number[]; color?: string }[]   // segments, bottom to top
  unit: string; yfmt?: string
  horizontal?: boolean
}
```

Rules:

- At most 5 segments. The server folds the sixth and smaller into `Other` before shaping.
- Colours from `SERIES_COLORS` in `charts/palette.ts`. `Other` is `var(--gray-300)`.
- Tooltip shows every segment and the total.
- Metric binding: x = `bucket_labels`, segments = `group_by` groups. Reuse the `series` the API already returns for a grouped line card.
- Query shape: label column = x, every other numeric column = a segment.

### 7. Exception table

`TableCol.type` gains `'rag'`. `TableData` gains `only?: 'breached' | 'all'` and `hiddenCount?: number`.

Rules:

- A `rag` column renders a 8px dot and the word, red first in the default sort.
- With `only: 'breached'`, the server removes `green` and null rows before returning and sets `hiddenCount`. The card footer reads `12 breached · 188 OK hidden` with a toggle to show all. The toggle does not save.
- Query cards: `shape.rag` names the column. `QueryBinding` gains `only?: 'breached' | 'all'`.
- Report cards: `ReportBinding` gains `only?: 'breached' | 'all'` and `rag_column?: string`. A report without a RAG column cannot set `only`.
- Add this as the default view for seeded manager boards: late shipments, planned receipts over the arrival tolerance, cycle counts with a variance.

### 8. Waterfall (new type `waterfall`)

```ts
export interface WaterfallData {
  steps: { name: string; value: number; kind: 'delta' | 'total' }[]
  unit: string; yfmt?: string
}
```

Rules:

- Floating bars for `delta` steps, full bars from zero for `total` steps. Positive deltas `var(--accent)`, negative `var(--gray-400)`, totals `var(--gray-900)`.
- Connector lines between bars in `var(--border)`.
- Query cards only in this release: label column = step name, first numeric column = value, `shape.total_rows` lists the labels that are totals (default: the last row).
- No metric binding. Hide `waterfall` in the Bind Metric dialog.

### Donut

- Remove `donut` from `AddCardMenu`, from the assistant tool enums and from the prompt text in `ct_api/app/ai/prompt.py`. Add one line to the prompt: "Use `stacked_bar` for composition, never donut."
- `CardType` keeps `'donut'`. `DonutCard`, `DonutCardLive`, `Donut.tsx` stay. Existing cards render.

## Where this touches the code

UI (`ct_ui/src`):

- `types/card.ts`: new data interfaces, `CardType` union, `TargetSource`, `MetricBinding.target`, `QueryShape` fields.
- `components/charts/`: `Bullet.tsx`, `Heatmap.tsx`, `StackedBar.tsx`, `Waterfall.tsx`, each with a test. `LineChart.tsx` series roles. `BarChart.tsx` horizontal, sort, target, rag.
- `components/cards/`: `BulletCard(.Live)`, `HeatmapCard(.Live)`, `StackedBarCard(.Live)`, `WaterfallCard`; `KpiCard` target badge; `TableCard` rag column and breached footer; `CardBody.tsx` routing for the four new types.
- `lib/metricCard.ts`: `metricValueToBullet`, `metricValueToHeatmap`, `metricValueToStackedBar`; target and last-year series in `metricValueToLine`; target in `metricValueToKpi`.
- `components/board/BindMetricDialog.tsx`: card type list, target picker (metric / threshold / value), compare last year, horizontal and sort. Grey out `group_by` for heatmap.
- `components/board/AddCardMenu.tsx`: the new types, donut removed.
- `styles` / `docs/ui-style-guide.md`: the three band greys and the RAG dot.

API (`ct_api/app`):

- `schemas/atlas.py`: card type enum, `MetricBinding.target`, `QueryShape`, `QueryBinding.only`, `ReportBinding.only`/`rag_column`. Any DB check constraint on `atlas_cards.type` gets an Alembic migration.
- `atlas/query_shapes.py`: `CHART_TYPES` gains `bullet`, `heatmap`, `stacked_bar`, `waterfall`; `shape_result` branches; `Other` folding; breached filtering; tests in `tests/test_query_shapes.py`.
- `metrics/` and the `GET /values` route: `target`, `target_series`, `variance`, `variance_pct`, `series_ly`. Target metric evaluated under the same `current_scope`.
- `ai/tools/sql.py`, `ai/tools/metrics.py`, `ai/prompt.py`: new types in the tool enums, donut removed, one paragraph telling the assistant which chart to pick: KPI for one number, line for change over time, bullet for actual vs target, horizontal bar for comparing categories, heatmap for hour × day, stacked bar for composition, exception table for breaches, waterfall for cycle time.
- `seed_atlas`: one example card of each new type on the demo board, bound to `kv_` measures that exist (`kv_plan_pick_shippers`, `kv_plan_pick_units`, the budget measures on `dv_budget`).

Power BI: nothing. The DAX export is unchanged.

## Phases

Phase 1 — targets and the bullet.
Target binding and `GET /values` changes. KPI target badge. Line target series. Horizontal sorted bar with target. `bullet` type. Donut hidden.

Phase 2 — the manager board types.
`heatmap`, `stacked_bar`, exception table mode on query and report cards.

Phase 3 — the rest.
`waterfall`. `compare_last_year` series on line cards. Seeded example cards. Style guide update.

## Acceptance

1. A KPI card bound to `picks` with `target = {kind:'metric', metric_id:'budget_picks'}` shows the variance to budget in the badge and `vs budget` in the footer. Removing the target returns the old badge.
2. A bullet card bound to a metric with `group_by = 'section'` shows one row per section on one shared scale, target tick from the budget metric, bands from the metric's thresholds, in greys.
3. A bar card with `group_by = 'carrier'` saved from the dialog is horizontal and sorted descending. A card saved before this change still draws vertical.
4. A heatmap card bound to `picks_per_hour` over `7d` at `1h` shows 7 columns and the warehouse's working hours as rows, no empty columns, nulls hatched.
5. A stacked bar query card with 8 numeric columns shows 5 segments and `Other`.
6. A table query card with `shape.rag = 'status'` and `only = 'breached'` hides green rows and the footer counts them. The toggle shows them without saving.
7. A waterfall query card with 6 rows draws 5 deltas and 1 total.
8. `donut` is not offered in Add Card or by the assistant. An existing donut card still renders.
9. `npm run typecheck`, `npm test` and `pytest` pass. Every new chart renders in light and dark theme at 320px and 1200px card width (test with the existing `ResizeObserver` mock in `src/test/setup.ts`).
10. `GET /values` for a card with a target metric the caller's tenant cannot read returns `target: null` and HTTP 200.

## Not in scope

- Board templates for an executive and a manager board. Separate spec.
- Alerts from a target breach. The alerts roadmap item covers that.
- A gauge. Not adding one.
- Map, scatter, box plot. Nothing on the FRD measure list needs them.
- Changing how `kv_` views or budgets are built. Targets are read from existing metrics.
