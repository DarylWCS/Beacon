# Beacon KPI Value Card — Implementation Plan

> **For agentic workers:** Steps use checkbox (`- [ ]`) syntax for tracking. Phase 0 is decisions and the review below.

**Goal:** A `kpi` card variant that shows how far through today's plan the warehouse is right now: one number or percentage in its RAG colour, a progress bar with a tick at 100%, and `1,260 of 1,500` underneath, judged against the plan *so far* rather than the whole day's.

**Spec:** `docs/superpowers/specs/2026-10-18-beacon-kpi-value-card-design.md`, building on the chart-types targets (`docs/superpowers/specs/2026-10-16-beacon-chart-types-design.md`).

**Architecture:** No new card type. `MetricBinding` and `QueryShape` gain `variant` and `show`. `GET /values` gains two opt-in parameters, sent only by value cards: `rag_basis=percent_of_target` (thresholds judge value ÷ target × 100) and `elapsed_target=true` (a plan metric is scaled to the share of today's working hours already gone). `KpiCard` draws the new variant; everything else about KPI cards is unchanged.

**Checked against the code on 2026-10-18** (main `c80b8d3`):

- **`KpiData` already has a target.** The chart-types work added `target`, `variance`, `variancePct`, `targetLabel`, `targetNote` and `targetSpark`, filled by `metricValueToKpi` from `/values`. The spec's new `benchmark` field would duplicate `target`.
- **Targets are read with the card's window.** `_with_target` evaluates a target metric over the same window and bucket as the card. A daily plan measure (`plan_pick_shippers` on `dv_planned_shipment_line`, time column `ship_date`) therefore gives the whole day's plan at 06:01, which is the spec's "red every morning".
- **The acceptance metrics do not exist.** There is no `picks_released` or `plan_picks`. `plan_pick_shippers_m` (Planned picks) is the plan. The actual picks measure `picks_shippers` reads `dv_assignment` by assignment time, including picks made ahead for later ship dates, which is why `picking_pct_compl` reads 285% for 15 Oct. A like-for-like actual is the plan lines' own `released_shippers` by `ship_date`.
- **Working hours exist as Parameters** (`shift_start`, `shift_end`, per facility or tenant-wide; Phase 2 of the AI question card). None is set yet. `dv_calendar` has days only.
- **`bind_card` is a strict tool.** Earlier, three strict tools tripped "Schema is too complex" (`create_query_card` was made non-strict for it), so two more enum properties on `bind_card` need checking against the API.
- **Board seeding** only reaches an empty database (`seed_atlas`); `POST /boards/examples` returns an existing board untouched.
- **No dark theme** in Beacon (calm / precise / soft), as noted in the chart-types plan.

**Status 2026-10-18: built** on `feat/kpi-value-card`. Checked live on Cloud: `picks_released` (new measure `released_shippers`, thresholds red < 80 / amber < 95 / green >= 95) against `plan_pick_shippers_m` reads 97,089 of 104,503 for 15 Oct = 92.9 %, amber -- the raw-value rule called the same number green, which is what `rag_basis=percent_of_target` is for. For a past day the share is 1 (the whole plan); today has no plan lines on this PC, so the card says "no plan set". The 09:00 / 281 case (acceptance 4) is covered by the API tests with facility 1's 06:00-22:00 shift. Deviations:

- **`bind_card` is no longer a strict tool.** With `variant` and `show` added, the strict grammar dropped `target_metric_id` from every call (12 rounds, refused each time); non-strict, the assistant made the card in one call. `additionalProperties: false` stays, and the function checks its arguments, as `create_query_card` does (K9's fallback).
- **The as-of time** is the metric's freshness `as_of` (when its measures last refreshed), top right of the card body (K7).
- **`KpiData.raw`** carries the value as a number for the percentage (`value` is formatted text); a query kpi sets it too.
- **The footer** says "plan so far" when the target was cut to the elapsed shift, with the whole day's plan in its tooltip.

---

## Spec review — amendments this plan assumes

| # | Finding | Resolution |
|---|---|---|
| **K1** | `benchmark` duplicates `KpiData.target`. | No new field: the value variant draws from `target` (and `targetLabel` for the footer word). `KpiData` gains only `variant`, `show`, `targetFull` (the whole period's plan, see K4) and `asOf`. |
| **K2** | `picks_released` / `plan_picks` do not exist, and `picks_shippers` is not comparable with the plan. | Phase 0 creates measure `released_shippers` (`dv_planned_shipment_line`, `released_shippers`, time `ship_date`, 1d, facility / warehouse / section / company) and metric `picks_released` ("Picks released"). Acceptance uses `picks_released` against `plan_pick_shippers_m`. Both read the same view and time column, so they compare. |
| **K3** | Thresholds on percent of target need the target first. | With `rag_basis=percent_of_target`, `/values` evaluates the metric's rules on `value ÷ target × 100` after the target is read, and returns `pct_of_target`. No target (null or 0) gives `rag: null`. The default (`value`) is unchanged, so no existing card changes colour. |
| **K4** | Elapsed plan: when, and for which targets. | Opt-in `elapsed_target=true` (value cards send it). It applies only when the target is a **metric whose formula is additive** (a measure or a sum of measures, the rule stacked bars already use) and only to the **bucket in progress**. The elapsed target is `sum(target_series[:-1]) + target_series[-1] × share`. A window ending on a past day (`as_of`) has share 1. `/values` returns `target` (elapsed), `target_full` (the whole period) and `elapsed_share`. A ratio target (e.g. a % plan) is never scaled; `target_note` says so. |
| **K5** | Clock time or working hours (spec's open decision). | **Recommended: clock time across the shift from Parameters.** The share is `(now − shift_start) ÷ (shift_end − shift_start)`, clipped to 0–1, using the card's facility (its filter, else the board's) and then the tenant-wide value. Without `shift_start` / `shift_end` the share runs over the clock day (00:00–24:00), and `target_note` says "no shift set, using the whole day". Read from `ct_config.parameters` in Postgres, before `/values` releases its session. Decision 0.1 confirms. |
| **K6** | Query cards. | `shape.variant` / `shape.show` pass through `query_shapes` to the kpi dict. The benchmark is `shape.target` (a column) or `shape.target_value`. Colour comes from a `shape.rag` column when the query has one, else text colour. There is no metric thresholds or elapsed scaling on the query path. |
| **K7** | `as_of` time "on the title row". | The title row is `CardShell`'s. The time goes at the top right of the card body in the same style. It is the time the value was read (`/values` freshness `as_of`). |
| **K8** | The example card. | Added to `EXAMPLE_CARDS` (new examples boards), to `LIBRARY` as a sample item (`ex_kpi_value`, Progress against plan), and created once on this PC's Chart examples board through the API. |
| **K9** | `bind_card` strict schema. | Add `variant` and `show` to `bind_card` and `create_query_card` (non-strict). If the strict grammar overflows again, `bind_card` becomes non-strict like `create_query_card`, with `validate_args`. |
| **K10** | Dark theme, 320 / 600 px. | Checked in calm / precise / soft at 320 and 600 px; tokens only, so a dark theme needs no change. |

---

## Phase 0 — Decisions and set-up

- [x] **0.1 Elapsed basis (K5).** Decided 2026-10-18: clock time across `shift_start`–`shift_end` from Parameters, the whole clock day when unset. Facility 1's shift is keyed in Parameters as 06:00–22:00 (effective 2026-09-01), so acceptance 4 can be checked on real data.
- [x] **0.2 Metrics (K2).** Decided 2026-10-18: thresholds on `picks_released` itself (the recommendation). Create `released_shippers` and `picks_released` (`scripts/create_question_measures.py` gains them, or a sibling script), with the spec's thresholds on percent of plan: red `< 80`, amber `< 95`, green `>= 95`. These thresholds only mean "percent of plan" on a value card (`rag_basis`); a trend card on `picks_released` would read them against raw shippers. Alternative: put them on a ratio metric `picks_released_pct` instead. **Recommended:** thresholds on `picks_released` itself, since a trend card on a raw count has no use for them.

## Phase 1 — API

- [x] **1.1 Schemas.** `MetricBinding.variant: Literal['trend','value'] | None`, `show: Literal['value','percent'] | None`; same on `QueryShape`. A value variant requires a target on the binding (422 otherwise; "no plan set" is a target that reads null, not a missing one).
- [x] **1.2 `rag_basis` (K3).** `compute_values(..., rag_basis='value'|'percent_of_target')`; after `_with_target`, recompute `rag` on the percentage and add `pct_of_target`. Route parameter. Tests: 67 / 84 / 98 % give red / amber / green for plans of 150 and 15,000 (acceptance 3); no target gives null.
- [x] **1.3 Elapsed target (K4, K5).** `elapsed_target=true`; `shift_share(db, scope, facility, now)` from `ct_config.parameters`; additive check (reuse the stacked-bar rule); the formula in K4; `target_full`, `elapsed_share`, `target_note`. Tests: 09:00, plan 1,500, shift 06:00–22:00 gives 281.25 (acceptance 4); past `as_of` gives the full plan; a ratio target is not scaled; no shift set uses 00:00–24:00 with a note; a 7-day window scales only today's bucket.
- [x] **1.4 Query shape (K6).** `query_shapes` passes `variant`, `show`, the target and `rag` to the kpi dict. Test.
- [x] **1.5 Assistant (K9).** `variant` / `show` on `bind_card` (and `create_query_card` shape); the prompt line from the spec; a test that the tool set still builds (schema size) and that a value binding without a target is refused.
- [x] **1.6 Examples (K8).** `EXAMPLE_CARDS` entry, `LIBRARY` sample `ex_kpi_value`, and the live card on this PC.

## Phase 2 — Beacon

- [x] **2.1 Types and mapping.** `KpiData.variant`, `show`, `targetFull`, `asOf`; `MetricBinding` / `QueryShape` fields; `metricValueToKpi` passes them; `KpiCardLive` sends `rag_basis=percent_of_target&elapsed_target=true` for a value card.
- [x] **2.2 `KpiCard` value variant.** As the spec: 40 px number in the RAG colour (text colour when null), `%` or unit at 18 px, the 8 px bar to `min(v/t, 1.1)/1.1` with the 2 px tick at `1/1.1`, `▸` over 110%, footer `1,260 of 1,500` + target label (`show: 'value'`: `84% of plan`), `as_of` time top right, `no plan set` without a target. The bar is a small component beside `charts/Bullet.tsx`, sharing its clip rule.
- [x] **2.3 Bind dialog.** On a `kpi` card a `Style: Trend | Progress` control. Progress shows `Show as: Percent | Value` and makes the Target picker required; with a metric target the dialog notes "compared to the plan so far today".
- [x] **2.4 Tests.** `KpiCard`: red / amber / green, over 110% `▸`, `show: 'value'` footer, no target; a card without `variant` renders exactly as before (acceptance 7). Dialog: Progress requires a target. `npm run typecheck`, `npm test`.

## Acceptance (the spec's, with K2 names)

1–3, 5–8 as the spec, with `picks_released` for `picks_released` and `plan_pick_shippers_m` for `plan_picks`. 4 needs `shift_start` 06:00 and `shift_end` 22:00 in Parameters (0.1), or is checked in the API test with those values. 8: themes calm / precise / soft (K10).

## Risks

- **The data is a snapshot that ends on 15 Oct.** On this PC "today" has no plan lines, so the live card shows `no plan set` unless the board's Date is 15 Oct. With a past Date the share is 1 (the day is over), so the elapsed rule is only visible live once data streams in, or in the tests.
- **A plan keyed by ship date is all there at the start of the day.** The elapsed rule assumes the plan should be worked evenly across the shift. For picking released in waves that may be early or late by design. A per-hour plan (budgets by hour) would replace the even spread; not in scope.
- **Thresholds on a count metric** read as percentages only on a value card (0.2).
