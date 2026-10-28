# Beacon charts

Which chart to use on a Beacon board, where each one gets its data, and the rules each follows. Design: `docs/superpowers/specs/2026-10-16-beacon-chart-types-design.md`; build record: `docs/superpowers/plans/2026-10-16-beacon-chart-types.md`.

Every chart is hand-drawn SVG in `ct_ui/src/components/charts/` (no chart library), sized by `ResizeObserver`, coloured only through CSS tokens (`ct_ui/src/styles/tokens.css`), and drawn from the same data shape whether the card is bound to a metric (`GET /values`), a stored query (`app/atlas/query_shapes.py`) or static sample data.

## Choosing a chart

| Use | Card type | Data |
|---|---|---|
| One number, with variance to target | `kpi` | metric or query |
| Change over time, with target and last year | `line` | metric or query |
| Actual against target, one row per item | `bullet` | metric (optionally grouped) or query |
| Comparing categories | `bar`, drawn across and sorted | metric with `group_by`, or query |
| When work happens: hour of day x day | `heatmap` | hourly metric over whole days, or query |
| Composition: 3 to 5 parts | `stacked_bar` | additive metric with `group_by`, or query |
| Breaches only | `table` with a RAG column | query or report card |
| A cycle time broken into steps | `waterfall` | query only |
| ~~Share~~ | ~~`donut`~~ | no longer offered; existing donut cards still render |

## Targets

A target belongs to the card's binding, not to the chart: `MetricBinding.target` is `{kind: 'metric', metric_id}` (a budget or plan metric), `{kind: 'threshold'}` (the number in the metric's green rule) or `{kind: 'value', value}`. `GET /values?target=...` reads a target metric exactly as the card -- window, bucket, filters, board variables, tenant -- and returns `target`, `target_series` (or `groups.target`, matched by label), `variance` and `variance_pct`. A target that cannot be read (missing, coarser than the bucket, failing) is `null` with a `target_note`; it never fails the card.

**0 is a target; `null` is no target.** A metric may rightly aim for zero (no shorts, no damages). A target metric with no rows in the window -- nobody keyed a budget -- is `null` ("No Budget picks for this period."), even though its sum is 0; a bucket without rows is a gap (`null`) in `target_series`, and the line breaks there; a window only partly keyed says so in `target_note`. A grouped target is 0 for a group budgeted at zero and `null` for a group not budgeted. Against a 0 target the KPI change shows the plain difference (there is no percentage of zero). The KPI card puts the `target_note` in its footer's tooltip, beside what the change is against.

- **KPI**: with a target the change beside the number is the variance (`▼ 7.7%`, or `▼ 0.8pp` for a `%` metric) and the footer reads "vs budget picks"; the target is a dashed grey line under the sparkline.
- **Line**: the target is a dashed `--gray-400` series; last year (`compare_last_year`, `series_ly`) a light `--gray-300` series.
- **Bar**: one dashed line across every bar, drawn across or upright.
- **Bullet**: a dark tick per row, drawn on top.
- **Heatmap**: cells at or past the target get a dark border.

## Rules worth knowing

- **Bars**: a bar saved from Connect to metric is drawn across and sorted largest first (`horizontal`, `sort` on the binding). A card saved before those existed has neither and stays vertical and unsorted until it is re-saved.
- **Bullet bands** come from the metric's red and amber rule numbers, in greys (`--band-poor`, `--band-mid`, `--band-good`), reversed when lower is better. Only the value bar carries red / amber / green, so a row of bullets does not read as a wall of alarms and colour-blind readers lose nothing.
- **Heatmap**: needs `bucket = 1h` and a window of whole days (7d, 14d), and takes no `group_by` (the card refuses it on save). Gaps are hatched: `GET /values` returns `has_data` beside `spark`, so "no rows in this hour" is not drawn as zero. Rows are the hours with data on at least one day.
- **Stacked bar**: the top 5 groups and `Other` (grey) per bucket, from `GET /values?stack=true`; `Other` is the metric total minus the named groups, so a stack always adds up. Only a metric that is a count or a sum can be stacked; a rate is a 422 that suggests a split line. Query cards fold the sixth and later numeric columns into `Other`.
- **Exception tables**: `shape.rag` (query cards) or `rag_column` (report cards) names a column holding `red` / `amber` / `green`. It is drawn as a dot and the word, red first; with `only: 'breached'` the card shows the red and amber rows and "12 breached · 188 OK hidden". The card's Show all toggle re-queries without saving.
- **Waterfall**: one row per step; `shape.total_rows` (default: the last row) are totals standing on zero, the rest float from the running total. Positive deltas `--gray-600`, negative `--gray-400`, totals `--data-strong`.

## Examples

Add Card → Charts has a sample of each type. **Chart examples** in the left rail (`POST /api/v1/boards/examples`) makes a board once with each type bound to the live metrics that exist (`pick_shippers_m` against `budget_picks_m`, `received_shippers_m` by supplier, `pick_rate` by hour, `fill_rate_qty` against its threshold), plus the waterfall and exception-table samples.

## Visual rules

Beacon reads as one quiet surface where only the numbers that need attention carry colour.

- **Colour means RAG.** Red, amber and green (`--neg`, `--warn`, `--pos`) are the only colours on a board. Data with no RAG meaning -- a line, bars, a heatmap, spark bars -- is ink: `--data` (gray-700) and `--data-strong` (gray-900). The accent blue is for the brand mark, links and focus rings, nothing else; there is no card type chip. Extra series hues (`SERIES_COLORS` after the first) appear only when a chart has two or more real series.
- **Six text sizes**: `--fs-xs` 11px (mono only: axis labels, counts, keys), `--fs-sm` 12px (secondary: footers, column headers, labels), `--fs-md` 13px (body, card titles), `--fs-insight` 15px (the AI question headline), `--fs-lg` 17px (board title, brand, units), `--fs-kpi` 32px (the KPI number, the only large text). No half pixels. A long KPI value is shortened (126K, 1.26M), never shrunk.
- **Two radii**: `--radius` 8px for cards and modals, `--radius-sm` 6px for everything smaller. Fully round only for the avatar, badges, dots and toggles.
- **Flat cards**: a 1px `--border` and no shadow. Hovering a card shows its drag handle and menu and nothing else; a shadow means something is lifted (a menu, a card being dragged).
- **Contrast**: every text colour is at least 4.5:1 on `--surface` (white). `--text-faint` (gray-500) is exactly 4.5:1, so it is for text on cards and the toolbar, not on the grey page background.
- **A KPI card** is a title, the number with its change, a sparkline (grey, the last point in the RAG colour) and one footer line: what the change is against on the left, the time on the right. Other metric cards keep the "as of" stamp underneath.

There is one theme. The theme, accent and dot-grid settings were removed in October 2026 (the API still stores them in `atlas_prefs`; the UI ignores them). Because every colour is a token, a dark theme would need no chart changes.
