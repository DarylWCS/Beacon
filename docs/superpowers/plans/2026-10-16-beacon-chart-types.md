# Beacon Chart Types — Implementation Plan

> **For agentic workers:** Steps use checkbox (`- [x]`) syntax for tracking. Phase 0 is decisions and the review below; Phases 1–3 follow the spec's phases.

**Goal:** Give the executive and manager boards the chart types they need: KPI with variance to target, line with target and last year, bullet, horizontal sorted bar, heatmap, stacked bar, exception table and waterfall. Stop offering donuts.

**Spec:** `docs/superpowers/specs/2026-10-16-beacon-chart-types-design.md`. Read with this plan; the plan does not repeat its rendering rules.

**Architecture:** No new services, tables or libraries. Hand-drawn SVG charts in `ct_ui/src/components/charts/`, as `LineChart.tsx` and `BarChart.tsx` are. A card's **target** lives on its binding (`MetricBinding.target`, `QueryShape.target`/`target_value`). `GET /values` evaluates a target metric with the card's own window, bucket, filters and board variables. New card types go through all three existing paths (metric binding, query binding via `app/atlas/query_shapes.py`, static `data`), except `waterfall`, which is query and static only.

**Tech stack:** ct-api (FastAPI, `app/metrics/service.py`, `app/atlas/query_shapes.py`, pytest), Beacon (`ct_ui`: React 19, TypeScript, Vitest).

**Checked against the code and the live stack on 2026-10-16** (main `caca997`; #38 KPI fit and #39 sparkline columns open, both running locally from `local/deployed`):

- **Card types.** `atlas_cards.type` has a check constraint, `type in ('kpi','line','bar','donut','table','form')`. It is in the model (`app/models/atlas.py`), in Alembic `006`, and is not yet re-created at startup.
- **Bucket gaps.** `GET /values` turns every empty bucket into **0**: `to_spark` and the `"spark"` line in `_series` both do. So today a card cannot tell "no data" from "zero".
- **Last year.** It exists only as two totals, `value_ly` and `delta_yoy` (`_series`, `with_ly`). There is no last-year series.
- **Groups.** Grouped bars are limited to `TOP_N = 12` and grouped lines to `TOP_SERIES = 8`. Neither folds the rest into `Other`.
- **Add Card menu.** It is the server's `LIBRARY` (`app/atlas/seed.py`), not a list in the UI. Donut appears there once (`carriermix`). The Bind Metric dialog has its own list, `CHART_TYPES = ['kpi','line','bar','donut']`.
- **Assistant.** `ai/tools/metrics.py` has `CHART_TYPES`, `GROUPED_TYPES` and `SPLITTABLE_TYPES`, all with donut. `ai/tools/sql.py` has its type enum, and `ai/prompt.py` line 58 mentions donut.
- **Board seeding.** `seed_atlas.py` seeds boards **only when the user has none**. Every existing database already has boards, so "a seeded example card on the demo board" would never appear on them.
- **Metrics that exist.** `fill_rate_qty` is the only metric with thresholds. `pick_shippers` (1h; section, warehouse, employee) and `pick_rate` (1h) can draw a heatmap. `budget_picks` and `pick_capacity` exist as **measures** on `dv_budget` (1d), but **not as metrics**. `picks_vs_budget_pct` is a metric.
- **Style guide.** `docs/ui-style-guide.md` is the ct-config (SCconnect) guide. Beacon's colours are tokens in `ct_ui/src/styles/tokens.css`, where `--gray-100/200/300/900` already exist.

---

## Spec review — amendments this plan assumes

| # | Finding | Resolution carried into the plan |
|---|---|---|
| **C1** | **The acceptance names do not exist.** There are no metrics `picks`, `budget_picks` or `picks_per_hour`, and no `carrier` breakdown on any metric. | Phase 0 creates the two metrics the acceptance needs: `budget_picks_m` = `budget_picks` (1d; warehouse, section) and `pick_capacity_m`. Acceptance 1 uses `pick_shippers` with target `budget_picks_m`. Acceptance 2 uses `pick_shippers` by `section`. Acceptance 3 uses `received_shippers_m` by `header_from_trader` (the nearest category breakdown to "carrier"). Acceptance 4 uses `pick_rate` over `7d` at `1h`. |
| **C2** | **The target must fit the card's bucket.** `budget_picks` is daily, and a card on `pick_shippers` at `1h` cannot evaluate a daily target. `GET /values` would 422. | A target whose detail level is coarser than the card's bucket returns `target: null` with `target_note: "budget is daily; use a 1d bucket"`, and never fails the card. The dialog warns when the target metric's `detail_level` is coarser than the chosen bucket. |
| **C3** | **"No data" is 0 today**, so the heatmap's hatched null cells (spec §5) cannot be drawn from `spark`. | `GET /values` adds `has_data: boolean[]` aligned to `spark`, true when a bucket has at least one source row. It comes from a `count()` beside the existing series sums, one more column in the same query. `spark` itself stays numeric and unchanged, so no other card changes. The heatmap uses `has_data` for the hatch. Its rows are the hours with data on at least one day, which gives "working hours, no empty columns". |
| **C4** | **No `Other`.** Grouped series stop at the top 8 with no remainder, so a stacked bar would not add up to the total. | For `stacked_bar`, the API returns the top 5 groups plus `Other` = ungrouped total − top 5, per bucket (5 named segments + `Other`, see C13), from the ungrouped series it already queries. A ratio metric cannot be split this way, so `Other` is only offered for additive formulas (a single measure, or a sum of measures). A ratio refuses `stacked_bar` with a 422 that says why. The query-card path folds columns beyond 5 into `Other` as the spec says. |
| **C5** | **The type constraint blocks new types.** An insert of a `bullet` card fails on the check constraint. | Alembic `017_card_types`, plus the same `DROP CONSTRAINT IF EXISTS` / `ADD CONSTRAINT` pair in the `main.py` startup list, as was done for `span`. The new list adds `bullet`, `heatmap`, `stacked_bar` and `waterfall`; `donut` stays. |
| **C6** | **Seeding never reaches existing databases** (`seed_atlas` skips any user who has boards). | The example cards become **library items** in `LIBRARY` (`app/atlas/seed.py`) under a new "Charts" group, so anyone can add them from Add Card. Add an idempotent `POST /api/v1/boards/examples` that creates a **Chart examples** board once, with one of each type bound to real metrics (C1). The demo seed (fresh database) also includes that board. |
| **C7** | **Removing donut from Add Card is a server change** (`LIBRARY`), and the Bind Metric dialog has its own list. | Remove `carriermix` from `LIBRARY`. Drop `donut` from `CHART_TYPES` in the dialog, but keep it in the list **when the card being edited is already a donut**, so that card can still be re-bound. Remove donut from the assistant's enums and prompt, and add the spec's "use `stacked_bar` for composition, never donut". |
| **C8** | **Thresholds as bands.** Only `fill_rate_qty` has thresholds, and company overrides exist (`company_thresholds`). | Bands use `thresholds_for(metric, tenant, company)`, the same rule as the RAG colour, so a card filtered to a company gets that company's bands. A metric without thresholds gets no bands (a plain track), not an error. `target.kind = 'threshold'` takes the number in the green rule, and is `null` with a note when there is no green rule. |
| **C9** | **"Cannot read the target" needs a meaning.** Metrics are not per-tenant: every `kv_` view holds all tenants, and `/values` scopes by tenant. | "Cannot read" means: the target metric is missing, its measures are not live, its breakdowns do not cover the card's filters, or its query fails. Each returns `target: null` plus a `target_note`, HTTP 200. The target is always evaluated under the same `current_scope`, so a tenant can never see another tenant's target. |
| **C10** | **Board variables.** The spec predates them. | The target metric gets the card's `as_of` and `board_filter` too, through the same `board_filters_for` rule, so the target follows the board. Covered by a test. |
| **C11** | **#38 and #39 are open and touch the same files** (`KpiCard.tsx`, `Sparkline.tsx`, `query_shapes.py`, the report engine). | Build on `main` **after #38 and #39 merge**. Until then, only the API-only tasks of Phase 1 (1.1–1.4) can start. |
| **C12** | **`variance_pct`** is not defined. | `variance_pct = (value − target) / abs(target) × 100`, rounded to 1 place; `null` when the target is 0 or `null`. With `good: 'down'`, a positive variance is bad. The badge colour follows `good`, as the delta does now. |
| **C13** | **The spec contradicts itself on stacked segments.** §6 says "at most 5 segments", but also "folds the sixth and smaller into `Other`", and acceptance 5 says "5 segments and `Other`". | Two of the three say 5 named + `Other`, so that is the rule: at most 6 segments drawn, the last always `Other`. 0.3 confirms. |
| **C14** | **Beacon has no dark theme.** Its themes are calm, precise and soft, all light (`ct_ui/src/styles/tokens.css`), so acceptance 9's "light and dark" cannot be checked as written. | Every chart colour is a token (`--band-*`, `--gray-*`, `--accent`, `--pos/neg/warn`), so a dark theme, when one is added, needs no chart changes. Acceptance 9 is checked in the three themes there are. |

---

**Status 2026-10-17:** Phase 1 built on `feat/beacon-chart-types` (API `1b02147`, Beacon in the next commit). Deviations: the vertical bar gets `sort` but not the target line or RAG colours; those are drawn only across, which is what the dialog saves. `CardUpdate.type` offers `bullet` only; the other new types join it with their phases, so a card cannot be switched to a type that does not draw yet (the database constraint already allows all four). The KPI badge with a target shows the variance as a percentage, or in points for a `%` metric (`−7.7%`, `−0.8pp`). Phase 2 built the same day (API `1b35626`, Beacon in the next commit). Deviations: the heatmap's "no group_by" and "bucket 1h" are refused when the card is saved (`PATCH /cards`, 422), not by `GET /values`, which does not know the card type; the dialog only offers hourly whole-day windows (7d, 14d) and greys the grouping out. A stacked bar has no target. A report card's exception mode is chosen in Connect to report (RAG column + "Breached rows only"); the breached / all toggle on the card re-queries without saving, on query and report cards alike. The assistant's query tables with a `rag_column` start breached-only.
Phase 3 built the same day (API `c6ab48d`, Beacon and docs in the next commit). Deviations: `POST /boards/examples` does not create metrics; it binds the ones that exist and drops a target metric that does not (budget_picks_m was created in 0.1). The waterfall and the exception table have no live source here, so the examples board carries their samples. The charts reference is `docs/beacon-charts.md` (not the ct-config style guide, see the checks above).

**Complete 2026-10-17.** Every task built and merged (#41, #43; small gaps in the follow-up PR). The vertical bar now draws the target line and RAG colours too, and the KPI card shows its `target_note` ("No Budget picks for this period.", partial coverage). Still to do outside this plan: a look in a browser, budgets keyed for `picks` to see real variances, thresholds on `pick_shippers` for bullet bands, and RAG columns in the manager-board reports (separate spec).

**Decided 2026-10-17: 0 is a target, null is no target** (e.g. a zero-shorts target). A target metric's sum over no rows is 0, so the rows decide (`has_data`): no rows in the window is `null` with a note, a bucket without rows a gap in `target_series` (lines break there), partial coverage a note. Fixed values, threshold rules and query target columns already treated 0 and NULL this way.

---

## Phase 0 — Decisions and set-up

- [x] **0.1 Metrics for the acceptance (C1).** Created 2026-10-16 through the API: `budget_picks_m` ("Budget picks", formula `budget_picks`) and `pick_capacity_m` ("Picking capacity", formula `pick_capacity`), both `shippers`, 1d, breakdowns facility / warehouse / section / company_code. `pick_capacity` became pre-aggregated as a result (it had no metric before). **Both read 0: no budgets are keyed yet** (`GET /api/v1/budgets` returns no rows). Acceptance 1 and 2 need budgets for activity `picks` keyed in ct-config Budgets for the test period; 3.3's examples endpoint still creates the metrics if a database lacks them.
- [x] **0.2 Substitutes confirmed** (2026-10-16): `header_from_trader` for "carrier", `pick_rate` for "picks_per_hour".
- [x] **0.3 Confirmed 2026-10-17 (C4 and C13):** `Other` only for additive metrics (a ratio refuses `stacked_bar`), and 5 named segments + `Other`.
- [x] **0.4 Branch** `feat/beacon-chart-types` from `main` after #38 and #39 merge (C11).

## Phase 1 — Targets, KPI, line, horizontal bar, bullet, donut hidden

**API**

- [x] **1.1 `MetricBinding.target` / `compare_last_year`** (`schemas/atlas.py`): a `TargetSource` discriminated union (`metric` / `threshold` / `value`), validated. `QueryShape.target`, `target_value`, `sort`, `bands`.
- [x] **1.2 `GET /values` target:** `target=metric:<id>` | `threshold` | `value:<n>`, as one query parameter, which `getMetricValue` sends from the binding.
  - For a metric target: evaluate it in `compute_values` with the card's `window`, `bucket`, `filters`, `as_of` and `board_filters` (C10).
  - It returns `target`, `target_series` aligned to `bucket_labels`, and `target_label` (the target metric's `display_name`).
  - Grouped (a bar or bullet with `group_by`): also `groups.target`, matched by label.
  - Each failure in C2/C9 becomes `target: null` + `target_note`.
  - Add `variance` and `variance_pct` (C12).
  - **Tests:** each kind; the same scope and filters; a daily target on an hourly card → null with a note; a missing metric → null, 200; board variables applied to the target; grouped targets matched by label.
- [x] **1.3 Bands:** `bands` on grouped and ungrouped responses for a bullet: the numbers in the red and amber rules, sorted, from `thresholds_for` (C8). Pure helper in `metrics/thresholds.py`, `band_edges()`, with tests.
- [x] **1.4 Card types (C5):** Alembic `017_card_types`, the startup `ALTER` pair, and the model constraint.
- [x] **1.5 `query_shapes`:** `bullet` (label, value, `shape.target` | `target_value`, `shape.bands`); `bar` gains `horizontal`/`sort`/`target`; `line` sets `role: 'target'` on the `shape.target` series; `kpi` gets `target`/`variance` from `shape.target`/`target_value`. Tests for each branch in `tests/test_query_shapes.py`.

**Beacon**

- [x] **1.6 Types** (`types/card.ts`): `TargetSource`, `MetricBinding.target`/`compare_last_year`, `KpiData.target`/`variance`/`variancePct`/`targetLabel`/`targetSpark`, `SeriesItem.role`, `BarData.horizontal`/`sort`/`target`/`rag`, `BulletData`/`BulletRow`, and `CardType` += the four new types.
- [x] **1.7 KPI target badge** (`KpiCard`, `metricValueToKpi`): with a target, the badge shows the variance and the footer reads `vs <target label>`. The target series is drawn as a dashed grey line under the sparkline on one scale. Without a target, nothing changes. **Tests:** badge text and colour by `good`, the footer, and the no-target path unchanged.
- [x] **1.8 Line roles** (`LineChart`, `metricValueToLine`): `target` dashed `--gray-400`, `previous` solid `--gray-300`; legend labels; the y max over every series. **Tests.**
- [x] **1.9 Horizontal sorted bar** (`BarChart`): horizontal layout, 24px per bar, up to 12 then scroll, full labels, `sort`, the target dashed line with its label, per-bar `rag`. **The default applies only on save from the dialog** (`horizontal: true, sort: 'desc'` written into the binding). The renderer's default stays vertical/unsorted, so stored cards do not change shape (acceptance 3). **Tests:** both orientations, sorting, the target line, and an old card unchanged.
- [x] **1.10 Bullet** (`charts/Bullet.tsx`, `cards/BulletCard.tsx`, `BulletCardLive.tsx`, `metricValueToBullet`): rows on one shared scale, grey bands (reversed for `lowerIsBetter`), the value bar in accent or RAG, the target tick drawn last, the `▸` clip, and a tooltip. **Tests:** one row and grouped; bands; the clip; the target on top; 320px and 1200px widths with the `ResizeObserver` mock.
- [x] **1.11 Bind Metric dialog:** the type list (kpi, line, bar, bullet, heatmap, stacked bar; donut only when editing a donut, C7). **Target** picker: none / metric (a select of metrics, with a warning when coarser than the bucket, C2) / threshold (disabled without a green rule) / value. **Horizontal** and **Sort** controls for bar. **Compare with last year** for line (wired in Phase 3; hidden until then). **Tests.**
- [x] **1.12 Donut hidden (C7):** remove `carriermix` from `LIBRARY`, update the dialog, the assistant enums (`metrics.py` `CHART_TYPES`/`GROUPED_TYPES`/`SPLITTABLE_TYPES`, `sql.py`) and `prompt.py`, adding the spec's chart-choice paragraph. Existing donut cards still render. **Tests:** the library has no donut; the assistant refuses `donut`; a stored donut renders.

## Phase 2 — Heatmap, stacked bar, exception tables

- [x] **2.1 `has_data` (C3):** a `count()` beside the series sums in `build_series_sql`, returned as `has_data` (also in `series` for grouped lines). **Tests:** a gap is false while `spark` stays 0; every existing card's response is unchanged otherwise.
- [x] **2.2 Heatmap** (`charts/Heatmap.tsx`, cards, `metricValueToHeatmap`): pivot `bucket_labels` × `spark`/`has_data` into hours × days with `bucketLabels` parts. Hours with no data on any day are dropped. Null cells are hatched; there is a single-hue ramp, a 5-step legend, and column labels thin out past 14. The metric path needs `bucket = 1h` and a whole-day window, and `group_by` is refused: a 422 from the API, greyed out in the dialog. Query path: `shape.label` × `shape.column` → value. **Tests:** the pivot, dropped hours, nulls hatched, the 422.
- [x] **2.3 Stacked bar** (`charts/StackedBar.tsx`, cards, `metricValueToStackedBar`): metric path from `group_series` with the top 5 + `Other` (C4; a ratio is a 422); query path with the 6th and later numeric columns folded into `Other` (acceptance 5); tooltip with every segment and the total; `horizontal`. **Tests:** both paths, `Other` adds up, the ratio refused.
- [x] **2.4 Exception table, query cards:** `TableCol.type = 'rag'` (dot + word, red first); `QueryBinding.only`; `shape.rag`. The server drops green and null rows and sets `hiddenCount`. The footer reads "12 breached · 188 OK hidden", and its toggle re-queries with `only=all` without saving. **Tests:** server filtering and count; the toggle does not PATCH the card.
- [x] **2.5 Exception table, report cards:** `ReportBinding.only` / `rag_column`. The report engine adds `WHERE rag_column IN ('red','amber')` when breached-only, plus one `count()` for `hiddenCount`. A report without that column refuses `only` (422). It builds on #39's engine, so it comes after that merges. **Tests.**

## Phase 3 — Waterfall, last-year series, examples, style

- [x] **3.1 Waterfall** (`charts/Waterfall.tsx`, `WaterfallCard`, `query_shapes` branch): floating deltas, totals from zero, connectors, `shape.total_rows` (default: the last row). Query and static only; hidden in the Bind Metric dialog. **Tests:** 6 rows → 5 deltas + 1 total (acceptance 7).
- [x] **3.2 `compare_last_year` series:** `series_ly` from the same series SQL with last-year bounds (`last_year_bounds` exists for the totals); `role: 'previous'` in `metricValueToLine`; the dialog checkbox shown. **Tests.**
- [x] **3.3 Examples (C6):** the "Charts" library group; `POST /api/v1/boards/examples` (idempotent: it creates the **Chart examples** board once, and the metrics from 0.1 if missing); and the same board in the fresh-database seed.
- [x] **3.4 Style:** the band greys and the RAG dot as tokens in `ct_ui/src/styles/tokens.css` (`--band-1..3`, checked in the dark themes), and a short "Charts" section in a Beacon doc. `docs/ui-style-guide.md` is ct-config's guide (see the checks above). Also: CLAUDE.md note.
- [x] **3.5 Acceptance pass:** run the spec's 10 checks with the C1 names; light and dark themes; 320px and 1200px cards; `npm run typecheck`, `npm test`, `pytest`.

---

## Acceptance (the spec's, with C1 names)

| # | Check |
|---|---|
| 1 | KPI on `pick_shippers` (1d) with target `metric:budget_picks_m` shows the variance and "vs Budget picks"; removing the target restores the old badge. |
| 2 | Bullet on `pick_shippers` by `section`: one row per section, one scale, target ticks from `budget_picks_m`, grey bands (from thresholds once set). |
| 3 | Bar on `received_shippers_m` by `header_from_trader` saved from the dialog is horizontal and sorted descending; a card saved earlier still draws vertically. |
| 4 | Heatmap on `pick_rate`, `7d` at `1h`: 7 columns, working hours as rows, no empty columns, nulls hatched. |
| 5 | Stacked bar query card with 8 numeric columns: 5 segments and `Other` (C13). |
| 6 | Table query card with `shape.rag = 'status'`, `only = 'breached'`: green hidden, the footer counts them, and the toggle shows them without saving. |
| 7 | Waterfall query card with 6 rows: 5 deltas, 1 total. |
| 8 | No donut in Add Card or from the assistant; a stored donut renders. |
| 9 | typecheck, tests and pytest pass; every new chart works in light and dark at 320px and 1200px. |
| 10 | `/values` with an unreadable target returns `target: null` and 200. |

## Risks

- **`has_data` changes the series SQL every card runs (2.1).** Keep it one extra aggregate in the same query, and run the `test_values` suite unchanged around it.
- **Target evaluation doubles a card's queries** (the target is a second metric). It is acceptable at board scale (the query cache, `kv_` pre-aggregation), but a board of 20 target cards should be timed on Cloud in 3.5.
