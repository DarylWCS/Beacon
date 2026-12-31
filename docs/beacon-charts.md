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

- **KPI**: with a target the change beside the number is the variance (`▼ 7.7%`, or `▼ 0.8pp` for a `%` metric) and the footer reads "vs budget picks"; the target is a dashed grey line with the sparkline. The gap sits in a pale pill in the threshold's status colour; without a target the status gets its own pill, in words, beside the change.
- **Line**: the actual is 3.5px near-black; the target a dashed `--plan` series; last year (`compare_last_year`, `series_ly`) a light `--gray-300` series. The period in progress is a hollow circle labelled "so far" (`partialLast`).
- **Bar**: one dashed line across every bar, drawn across or upright.
- **Bullet**: a dark tick per row, drawn on top.
- **Heatmap**: cells at or past the target get a dark border.

## Rules worth knowing

- **Bars**: a bar saved from Connect to metric is drawn across and sorted largest first (`horizontal`, `sort` on the binding). A card saved before those existed has neither and stays vertical and unsorted until it is re-saved.
- **Bullet bands** come from the metric's red and amber rule numbers, in greys (`--band-poor`, `--band-mid`, `--band-good`), reversed when lower is better. Only a value bar in breach is coloured, red or amber; one on plan is near-black, so a row of bullets does not read as a wall of alarms and colour-blind readers lose nothing.
- **Heatmap**: needs `bucket = 1h` and a window of whole days (7d, 14d), and takes no `group_by` (the card refuses it on save). Gaps are hatched: `GET /values` returns `has_data` beside `spark`, so "no rows in this hour" is not drawn as zero. Rows are the hours with data on at least one day.
- **Stacked bar**: the top 5 groups and `Other` (grey) per bucket, from `GET /values?stack=true`; `Other` is the metric total minus the named groups, so a stack always adds up. Only a metric that is a count or a sum can be stacked; a rate is a 422 that suggests a split line. Query cards fold the sixth and later numeric columns into `Other`.
- **Exception tables**: `shape.rag` (query cards) or `rag_column` (report cards) names a column holding `red` / `amber` / `green`. It is drawn as the word in a pale pill, red first; with `only: 'breached'` the card shows the red and amber rows and "12 breached · 188 OK hidden". The card's Show all toggle re-queries without saving.
- **Waterfall**: one row per step; `shape.total_rows` (default: the last row) are totals standing on zero, the rest float from the running total. Steps are the user's colour at 48%, steps that take away at 20%, totals `--data-strong`. The Tint design paints the step that grew amber; the data does not say which step grew, so nothing is amber yet.

## Examples

Add Card → Charts has a sample of each type. **Chart examples** under Boards in the left menu (`POST /api/v1/boards/examples`) makes a board once with each type bound to the live metrics that exist (`pick_shippers_m` against `budget_picks_m`, `received_shippers_m` by supplier, `pick_rate` by hour, `fill_rate_qty` against its threshold), plus the waterfall and exception-table samples.

## Visual rules

Beacon reads as one quiet surface where only the numbers that need attention carry colour.

- **Colour means RAG.** Red, amber and green (`--neg`, `--warn`, `--pos`) are the only colours that carry a status. Data with no status -- a line, bars, sparklines -- is near-black (`--data-strong`, `--data`), and in a chart of many bars only a breach is coloured. Bars use the brighter `--neg-bar`, `--warn-bar`, `--pos-bar`; pills pair a `-soft` fill with the plain token as text. The user's colour (`--accent`) styles the app and shades three charts where it means amount or part, never good or bad: the heatmap ramp, stacked segments (75 / 48 / 26 / 12%, near-black at the bottom, `Other` in `--seg-other`) and waterfall steps.
- **The headline card.** A board's first card, when it is a KPI, is filled with the user's colour; its text, sparkline and bar are `--on-accent`, at 60px when the card is two or more columns wide. Its status is a pill, because status-coloured text could vanish into the fill. Which card it is follows the board's order.
- **Eight text sizes**: `--fs-xs` 11px (counts, keys), `--fs-sm` 12px (footers, column headers, chart labels), `--fs-md` 14px (body, a KPI card's title), `--fs-insight` 16px (the AI question headline), `--fs-lg` 18px (chart card titles, brand, units), `--fs-title` 32px (the page's name), `--fs-kpi` 40px (the KPI number), `--fs-headline` 60px (the headline card's number). No half pixels. A long KPI value is shortened (126K, 1.26M), never shrunk.
- **Three radii**: `--radius` 28px for cards and modals, `--radius-tile` 20px for popovers and inner tiles, `--radius-sm` 6px for everything smaller. Fully round for buttons, inputs, pills, badges, the avatar, dots and toggles; buttons and inputs are at least 44px high.
- **Latest alerts**: up to six alerts beside the cards, under them below 1360px, and hidden while the chat is open. Alerts carry a time label and no date, so the list is not called "Today". Severities read Red, Amber and Info.
- **Flat cards**: no border and no shadow; white on the tinted page is the edge. Hovering a card shows its drag handle and menu and nothing else; a shadow means something is lifted (a menu, a card being dragged).
- **Contrast**: every text colour is at least 4.5:1 on `--surface` (white). `--text-faint` also passes on the page background (`--bg`), whatever colour the user picks. Text on `--accent` uses `--on-accent`; tinted text uses `--accent-strong`, never `--accent`, which may be too light to read.
- **A KPI card** is a title, the number with its change, a near-black sparkline and one footer line: what the change is against on the left, the time on the right. Other metric cards keep the "as of" stamp underneath.

There is one theme, tinted by a colour each user picks in Settings (`accent` in `atlas_user_prefs`, five presets or any hex). `lib/theme.ts` sets `--accent` and `--on-accent` on `<html>` and `tokens.css` derives the rest with `color-mix`; the last colour is also kept in the browser so a reload does not flash the default. A custom colour close to red or amber is allowed, with a note in the picker. The stored theme and dot-grid preferences are ignored. Because every colour is a token, a dark theme would need no chart changes.
