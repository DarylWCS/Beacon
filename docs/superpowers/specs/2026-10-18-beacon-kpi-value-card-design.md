# Beacon KPI value card (progress against a benchmark)

**Date:** 2026-10-18 · **Status:** requirement for Claude Code · **Repo:** `worldwidechainstores/control-tower-poc`

Save this file as `docs/superpowers/specs/2026-10-18-beacon-kpi-value-card-design.md`. Read `CLAUDE.md` and `docs/superpowers/specs/2026-10-16-beacon-chart-types-design.md` first; this spec builds on the target binding that spec added. Write the plan to `docs/superpowers/plans/2026-10-18-beacon-kpi-value-card.md` before changing code.

## Problem

Managers need cards that show how far through today's plan the warehouse is right now: picks released vs plan, pallets received vs scheduled, routes shipped vs planned. The KPI tile shows a sparkline and a change-vs-previous badge. Neither helps here. Yesterday finished at 100% and so did the day before, so the sparkline is a flat line, and "+2% vs yesterday" means nothing for a measure that resets every day.

What the reader needs is one number or percentage, coloured red, amber or green against the benchmark, and a visible gap to 100%.

## Decision

Build it as a **variant of the existing `kpi` card**, not a new card type. The binding, the target source, the query shape, the threshold evaluation and the RAG colour already exist. Only the rendering changes.

Design chosen (option B of the four reviewed on 18 Oct): big number or percentage in the RAG colour, a thin progress bar beneath it filled to value ÷ benchmark with a dark tick at 100%, and the fraction `1,260 of 1,500` in the footer. No sparkline. No vs-previous badge.

## Data

Add to `KpiData` (`ct_ui/src/types/card.ts`):

```ts
export interface KpiData {
  ...existing fields
  /** 'trend' is today's tile (sparkline + badge). 'value' is the progress card. Default 'trend'. */
  variant?: 'trend' | 'value'
  /** The comparison number. From MetricBinding.target. */
  benchmark?: number | null
  /** Whether the big number shows the raw value or value ÷ benchmark as a percentage. Default 'percent' for variant 'value'. */
  show?: 'value' | 'percent'
}
```

`rag` already exists on `KpiData` and keeps its meaning.

Add to `MetricBinding` and `QueryShape`: `variant?: 'trend' | 'value'` and `show?: 'value' | 'percent'`. Nothing else is new: `target` (metric | threshold | value) came with the 16 Oct spec and is the benchmark.

## Rendering (`cards/KpiCard.tsx`)

When `variant === 'value'`:

- Title row as today. Right-hand side shows `as_of` time (`15:42`) in mono, 12px, `var(--text-faint)`.
- Number: 40px, weight 700, letter-spacing −0.02em, colour from `rag` (`var(--neg)`, `var(--warn)`, `var(--pos)`); `var(--text)` when `rag` is null. With `show: 'percent'`, the `%` sign is 18px, weight 600, `var(--text-soft)`, 3px gap. With `show: 'value'`, the unit follows the same way.
- Bar: 8px tall, radius 4px, track `var(--gray-100)`. Fill is the RAG colour (or `var(--accent)` when `rag` is null), width = min(value ÷ benchmark, 1.1) ÷ 1.1 of the track. Tick: 2px wide, 16px tall, `var(--gray-900)`, at 1.0 ÷ 1.1 of the track (about 91%). A value over 110% clips at the track end and the number gets a `▸` suffix, the same rule as the bullet graph.
- Footer: left `1,260 of 1,500` in mono, right the benchmark label (`plan`, `budget`, `target`, taken from the target source: a metric's `display_name`, or the word `target`).
- No sparkline. No delta pill. `good: 'up' | 'down'` is ignored for this variant.
- Reuse the bullet graph's bar drawing from `charts/Bullet.tsx` if it has been built; otherwise draw it here and move it later.

When `benchmark` is null or 0: show the number in `var(--text)`, no bar, footer `no plan set`. Never divide by zero.

## Metric binding

`metricValueToKpi` (`lib/metricCard.ts`) fills `benchmark` from `MetricValue.target`, `variant` and `show` from the binding. `rag` comes from `MetricValue.rag` as now.

**Thresholds are evaluated on value ÷ benchmark, as a percentage**, when `variant === 'value'`. One set of rules then works for every plan size: `red: < 80`, `amber: < 95`. `GET /values` already evaluates thresholds; add the branch that divides by the target first when the card asks for it (new query parameter `rag_basis=percent_of_target`, default `value`).

**Elapsed-plan comparison.** A card compared against the whole day's plan is red every morning. `GET /values` already cuts a window at `as_of` and compares to the same elapsed point for its period-over-period delta. Apply the same rule to the target: when the target is a metric (a plan or budget measure on `dv_budget` or on planned shipment lines), evaluate it to the same elapsed point in the bucket as the actual. Decision needed from Daryl before build: whether the elapsed share is by **clock time** (14:00 of a 06:00–22:00 day = 50%) or by **working hours from the shift calendar** (`dv_calendar`). Default to clock time against the warehouse's working hours if no decision is made.

Query cards: `shape.target` or `shape.target_value` is the benchmark, as the 16 Oct spec already defines. `shape.variant: 'value'` selects the rendering.

## Bind dialog and assistant

- `BindMetricDialog`: on a `kpi` card add a `Style` control with two options, `Trend` and `Progress`. Choosing `Progress` shows `Show as: Percent | Value` and makes the `Target` picker required.
- Assistant (`ai/prompt.py`, `ai/tools/metrics.py`, `ai/tools/sql.py`): tool argument `variant` on KPI card creation; one line in the prompt: "For a measure that resets each day or week and is compared to a plan, use a `kpi` card with `variant: 'value'`."
- Seed one example card on the demo board: picks released vs `kv_plan_pick_shippers` for today.

## Where this touches the code

- `ct_ui/src/types/card.ts`, `components/cards/KpiCard.tsx`, `lib/metricCard.ts`, `components/board/BindMetricDialog.tsx`, `KpiCard.test.tsx` (three states plus the no-benchmark case).
- `ct_api/app/schemas/atlas.py` (`MetricBinding.variant`, `show`; `QueryShape.variant`, `show`), `atlas/query_shapes.py` (pass them through to the kpi dict), the `GET /values` route and `metrics/sql.py` (`rag_basis`, elapsed target), `ai/*`, `seed_atlas`.
- Power BI: nothing.

## Acceptance

1. A `kpi` card with `variant: 'value'`, `show: 'percent'` bound to `picks_released` with `target = {kind:'metric', metric_id:'plan_picks'}` shows `84%` in amber, a bar filled to 84 ÷ 110 of the track, a tick at 100 ÷ 110, and `1,260 of 1,500` in the footer. No sparkline, no delta pill.
2. The same card with `show: 'value'` shows `1,260` large and `84% of plan` in the footer.
3. Thresholds `red: < 80, amber: < 95` colour the card red at 67%, amber at 84%, green at 98%, whatever the plan size.
4. At 09:00 on a day with a 1,500 plan over 06:00–22:00, a card at 300 released shows green, because the elapsed plan is 281.
5. A value of 118% shows the bar full and `118% ▸`.
6. With no target the card shows the number in the text colour, no bar, and `no plan set`.
7. Existing `kpi` cards without `variant` are unchanged.
8. `npm run typecheck`, `npm test`, `pytest` pass. Light and dark themes checked at 320px and 600px card width.

## Not in scope

- A status word ("On plan", "Behind") on the card. Option C was not chosen. Can be added later as `stateLabel`.
- A washed card background. Option D was not chosen.
- Alerts when a progress card goes red. Covered by the alerts roadmap item.
