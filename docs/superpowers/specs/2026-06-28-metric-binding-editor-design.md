# Metric binding editor + inline metric creation (Slice 4) — design

> Status: **approved design, ready for implementation planning.**
> Builds on Slice 3 (`docs/superpowers/specs/2026-06-28-metrics-serving-layer-design.md`):
> the `/values` endpoint, `metric_binding` on cards, `KpiCardLive`, and the
> `metricValueToKpi` mapper already exist.

## 1. Goal

Let a user connect a dashboard card to a live metric — and disconnect it —
entirely from the dashboard UI (`ct_ui`), with no manual `PATCH`. As part of the
same flow, let the user create a new metric inline (a formula over **existing**
accumulators) without leaving the dashboard. This makes building live KPI cards
fully self-serve.

This is additive: unbound cards render exactly as today; the config UI
(`ct_config`) remains the home for authoring accumulators.

## 2. How a metric maps to ClickHouse (reference for the inline-create form)

A metric does **not** reference ClickHouse columns directly. It references
**accumulators** (the building blocks) by id; each accumulator carries the
column mapping. Example — "sum of column A ÷ sum of column B over the period":

1. Accumulator `weight_sum` — type `SUM`, source `{event_type: "Perform a Pick", field: "Picked Weight"}`
2. Accumulator `qty_sum` — type `SUM`, source `{event_type: "Perform a Pick", field: "Pick Qty"}`
3. Metric — `formula = "weight_sum / qty_sum"`, unit `"kg/unit"`

At view time, for a card bound with `window=7d&bucket=1d`, `/values` generates per
accumulator:

```sql
SELECT sum(picked_weight) AS v FROM ct_events.perform_a_pick_raw FINAL
WHERE timestamp >= {start} AND timestamp < {end}
```

then evaluates `weight_sum / qty_sum`. The sparkline runs the same per bucket and
divides each bucket; the delta runs it over the previous window; division by zero
→ `null` → the card shows "–".

Consequences surfaced in the inline-create form:
- **"For the period" comes from the card binding, not the metric.** The same
  metric can be viewed over different windows on different cards.
- **A summed field must be a numeric column** — the event type's field must be
  typed `number` so `ct-writer` promotes it as `Float64` (not `String`); `sum()`
  on a `String` column fails. `COUNT` accumulators don't touch a column.
- **The referenced accumulators must already exist** — the inline form composes
  existing accumulators; it does not author them (that stays in the config UI).
  The form shows available accumulator ids as reference chips.

## 3. Scope decisions (approved)

| Decision | Choice |
|---|---|
| Entry point | Card **⋯ menu** on **all card types**: "Connect to metric…" (unbound) / "Edit metric…" + "Disconnect" (bound) |
| Bound non-KPI card (no live renderer yet) | **Honest "coming soon" state** (`CardComingSoon`), not dummy data, not blocked |
| Dialog fields | **Metric + window/bucket + title + direction** (`good`) |
| Metric creation | **Pick existing + inline "＋ Create new metric…"** (formula over existing accumulators); accumulator authoring stays in config UI |
| Window/bucket control | **Presets + Custom** |
| Formula safety at create | **Validate on `POST`/`PUT /metrics`** (reuse `formula.py`): safe parse + every referenced id is an existing accumulator → 422 |

## 4. Backend changes (`ct_api`)

All small; `metric_binding` is a JSON column so no migration.

### 4a. Unbind path
The card update handler (`atlas_boards.py`, `PATCH /cards/{id}`) currently applies
`metric_binding` only `if data.metric_binding is not None`, so an explicit `null`
cannot clear a binding. Switch to detecting the field's presence:
`"metric_binding" in data.model_fields_set` → apply the value (a `MetricBinding`
or `None`); omitted → leave untouched. Mirrors the `current_version_field`
clearing pattern from Slice 2.

### 4b. Direction on the binding
Extend the `MetricBinding` schema (`schemas/atlas.py`) to:
`{ metric_id: str, window: str, bucket: str, good: Literal["up","down"] = "up" }`.
Stored on the binding (a per-card display choice). Existing bindings without
`good` default to `"up"`.

### 4c. Formula validation on metric create/update
In the metrics route (`api/routes/metrics.py`), validate `formula` on `POST` and
`PUT`:
1. Parse with `app.metrics.formula.referenced_accumulator_ids(formula)` — a
   `FormulaError` (unsafe/unparseable) → **422**.
2. Load accumulator ids; any referenced id not present → **422** naming the
   missing ids.
This protects the new dashboard form **and** the existing config UI (today a typo
creates a metric that only fails later at `/values`). It only rejects formulas
that were already broken — no behavior regression for valid metrics.

### 4d. "Blank KPI" library entry
Add a `blank_kpi` preset to `app/atlas/seed.py` `CARD_BUILDERS` + `LIBRARY`
(title "New KPI", neutral placeholder `KpiData`), so the self-serve flow is
*add blank KPI → connect a metric*.

### 4e. Read endpoints (no change)
`GET /api/v1/metrics` and `GET /api/v1/accumulators` already exist and return what
the dialog needs (`metrics`: id, display_name, unit; `accumulators`: id,
display_name, type). The dialog consumes them as-is.

## 5. UI changes (`ct_ui`)

### 5a. API client + hooks
- `api/metrics.ts`: add `listMetrics()` → `GET /metrics`; `createMetric(body)` →
  `POST /metrics`. (`getMetricValue` already exists.)
- `api/accumulators.ts` (new): `listAccumulators()` → `GET /accumulators`.
- `api/atlas.ts`: add `bindCard(cardId, {title, metric_binding})` and
  `unbindCard(cardId)` → `PATCH /cards/{id}` with `metric_binding` set or `null`.
- hooks: `useMetrics()`, `useAccumulators()` (TanStack Query); `useBindCard()`,
  `useUnbindCard()`, `useCreateMetric()` mutations that invalidate the boards /
  metrics queries (follow `hooks/useBoards.ts` style).

### 5b. `BindMetricDialog`
Opened from the card ⋯ menu. Fields:
- **Metric** — `<select>` of existing metrics + a `＋ Create new metric…` option.
  - Choosing create reveals an inline mini-form: **Name** (→ `display_name`;
    `id` = `slug(name)`, with a duplicate-id error surfaced), **Formula** (text;
    available accumulator ids shown as reference chips from `useAccumulators`),
    **Unit**. **Create** → `useCreateMetric` → on success the returned metric
    becomes the selection; a 422 shows inline.
- **Window** — preset `<select>` (`Last 24h · hourly` → `24h`/`1h`;
  `Last 48h · hourly` → `48h`/`1h`; `Last 7d · daily` → `7d`/`1d`;
  `Last 30d · daily` → `30d`/`1d`) + **Custom…** revealing numeric window + bucket
  with unit selectors (`h`/`d`).
- **Title** — text; auto-fills to the selected metric's `display_name` when a
  metric is chosen (overridable).
- **Good when** — higher / lower toggle → `good: "up" | "down"`.
- **Connect** → `useBindCard(cardId, { title, metric_binding: { metric_id,
  window, bucket, good } })` (one `PATCH`). In **Edit** mode the dialog pre-fills
  from the card's existing `metric_binding` + title.

Client-side validation before submit: a metric must be selected; **Custom** window
must be a positive integer multiple of the bucket (mirrors the endpoint's 422) —
shown inline.

### 5c. Menu wiring (`CardShell` / `Board`)
The ⋯ menu gains, by binding state:
- unbound → **Connect to metric…**
- bound → **Edit metric…** and **Disconnect**

`Board` owns the dialog state (like the existing `ExpandModal`) and the
disconnect action (`useUnbindCard`). `Disconnect` → `PATCH { metric_binding:
null }` → the card reverts (KPI → its static `data`; others → static).

### 5d. Rendering states (`CardBody`)
- kpi + `metric_binding` → `KpiCardLive`, now passed `binding.good`
- non-kpi + `metric_binding` → **`CardComingSoon`** (new): a small inline panel —
  `🔗 Live data connected · <type> rendering coming soon · <metric_id>`
- unbound → static card (unchanged)

`metricValueToKpi(mv, good = "up")` gains a `good` param; `KpiCardLive` passes
`binding.good` so "lower is better" KPIs color correctly.

## 6. Data flow

```
Card ⋯ → Connect to metric…
  → BindMetricDialog (loads metrics + accumulators)
      [optional] ＋ Create new metric → POST /metrics (validated) → select it
  → Connect → PATCH /cards/{id} { title, metric_binding:{metric_id,window,bucket,good} }
  → boards refetch → CardBody re-renders:
        kpi  → KpiCardLive (live value/delta/spark, colored by good)
        other→ CardComingSoon
Card ⋯ → Disconnect → PATCH /cards/{id} { metric_binding: null } → reverts
```

## 7. Error handling

- Metrics/accumulators list fails to load → dialog shows an inline message; the
  metric select is disabled.
- Inline create-metric `422` (unsafe formula / unknown accumulator / duplicate
  id) → shown inline in the create mini-form; the dialog stays open.
- Invalid custom window (not a positive multiple of bucket) → blocked client-side
  with an inline message; the endpoint's `422` is the backstop.
- Bind/unbind `PATCH` fails → error toast (existing toast store); the card is
  unchanged.
- Live value errors after binding → existing `KpiCardLive` error state.

## 8. Out of scope (later)

- Inline **accumulator** authoring (stays in the config UI).
- Live rendering for non-KPI card types — line/bar/donut/table (Slice 5:
  dimensional metrics / `group_by`).
- Multiple metrics per card; per-card thresholds/benchmarks display.
- Editing a metric's definition from the dashboard (only create + pick here;
  editing stays in the config UI).
- Card rename outside the binding dialog.

## 9. Testing

**ct_api**
- `PATCH /cards/{id}` with `{metric_binding: null}` clears an existing binding;
  with the field omitted leaves it untouched; with a value sets it.
- `MetricBinding` round-trips `good` (default `"up"` when absent).
- `POST /metrics` with an unknown-accumulator formula → 422; with an unsafe
  formula → 422; with a valid formula over existing accumulators → 201.
  `PUT /metrics` same validation.
- `blank_kpi` is present in the library/seed.

**ct_ui**
- `BindMetricDialog` lists metrics from `useMetrics`; shows accumulator chips;
  inline create posts and auto-selects the new metric; custom window inputs
  validate the multiple-of-bucket rule; title auto-fills from the chosen metric;
  the direction toggle sets `good`.
- Submitting issues one `PATCH` with `{title, metric_binding}`.
- `CardComingSoon` renders for a bound non-KPI card; `KpiCardLive` for a bound
  KPI card; static for unbound. Existing card tests unaffected.
- `metricValueToKpi(mv, "down")` flips the direction used by the KPI card.
- The ⋯ menu shows Connect when unbound and Edit/Disconnect when bound.
