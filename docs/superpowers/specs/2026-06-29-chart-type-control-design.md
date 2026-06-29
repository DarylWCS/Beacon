# Chart-type control (Slice 6a) — design

> Status: **approved design, ready for implementation planning.**
> Builds on Slice 4 (the binding editor / `BindMetricDialog`) and Slice 5
> (live line/bar/donut + the Group-by picker). Lets a user choose/change a
> card's chart type from the dashboard.

## 1. Goal

Let a user pick a card's chart type — **KPI / Line / Bar / Donut** — from the
Connect-to-metric dialog, instead of the type being fixed by which library card
they added. Selecting the type drives the existing Group-by picker, and the type
is persisted alongside the binding in one PATCH. This makes a single "Blank card"
the universal starting point for any chart.

Additive: existing cards, bindings, and library presets are unaffected; `table`
and `form` remain out of the chart-type switch.

## 2. Current state

- A card's `type` (`kpi/line/bar/donut/table/form`) is set at creation from the
  library preset (`seed.py` `CARD_BUILDERS`) and **cannot be changed** — `CardUpdate`
  has no `type` field.
- The Connect dialog (`BindMetricDialog`) binds a metric to whatever the card's
  type already is; its Group-by picker shows when `card.type` is `bar`/`donut`.
- Only `blank_kpi` exists as a neutral starting card; there are no blank
  line/bar/donut entries.
- `CardBody` routes a bound card to its live wrapper by `card.type`.

## 3. Scope decisions (approved)

| Decision | Choice |
|---|---|
| Control location | A **Chart type selector in the Connect dialog** (not blank library entries, not a standalone menu action) |
| Types offered | **kpi / line / bar / donut** (the live chart types; table/form excluded) |
| Persisting the change | One `PATCH /cards/{id}` carrying `type` + `title` + `metric_binding` |
| Data on type change | **Reset `card.data` to a per-type blank** (`BLANK_DATA[type]`) so a later Disconnect renders a clean empty chart |
| Starting point | Keep a single neutral card; relabel `blank_kpi` → "Blank card" (the selector covers the rest) |

## 4. Backend (`ct_api`)

### 4a. `CardUpdate.type`
`ct_api/app/schemas/atlas.py` — `CardUpdate` gains:
```python
type: Literal["kpi", "line", "bar", "donut"] | None = None
```
(The four switchable chart types; `table`/`form` are not reachable through this
path. `Literal` already exists as an import for `MetricBinding.good`.)

### 4b. `update_card` handler
`ct_api/app/api/routes/atlas_boards.py` — in the `PATCH /cards/{id}` handler, when
`type` is provided **and differs** from the card's current type, set the type and
reset the data:
```python
if data.type is not None and data.type != card.type:
    card.type = data.type
    card.data = seed.BLANK_DATA[data.type]
```
Apply this before the `metric_binding` handling. The DB `CheckConstraint` on
`atlas_cards.type` already restricts to valid types; `Literal` validation gives a
422 for anything outside the four.

### 4c. `BLANK_DATA` map
`ct_api/app/atlas/seed.py` — a module-level map of neutral, type-correct empty
data:
```python
BLANK_DATA = {
    "kpi":   {"value": "—", "unit": "", "delta": 0, "deltaLabel": "",
              "spark": [0, 0, 0, 0, 0, 0, 0, 0], "good": "up", "foot": "Connect a metric"},
    "line":  {"labels": [], "series": []},
    "bar":   {"labels": [], "values": []},
    "donut": {"segments": []},
}
```
(The `kpi` entry mirrors the existing `blank_kpi` builder's data.)

### 4d. Library relabel
`ct_api/app/atlas/seed.py` `LIBRARY` — relabel the `blank_kpi` item to
`"Blank card"` with desc `"Any chart · connect a metric"` (key and type
unchanged — it still starts as `kpi`; the dialog selector changes it).

## 5. UI (`ct_ui`)

### 5a. API + hook
`ct_ui/src/api/atlas.ts` — extend `bindCard` to carry an optional `type`:
```ts
bindCard: (cardId: string, patch: { title?: string; type?: string; metric_binding: MetricBinding }) =>
  apiClient.patch<Card>(`/cards/${cardId}`, patch),
```
`useBindCard` (`hooks/useMetrics.ts`) passes `type` through its mutation vars.

### 5b. `BindMetricDialog`
- Add `chartType` state initialized from `card.type` when it is one of the four
  chart types, else `'kpi'`.
- Add a "Chart type" `<select aria-label="Chart type">` (KPI / Line / Bar /
  Donut) at the top of the dialog body.
- Change `needsGroup` to read the **state**: `chartType === 'bar' || chartType ===
  'donut'` (was `card.type`). The Group-by picker and the Connect gate already key
  off `needsGroup`, so they now follow the selector.
- Include `type: chartType` in the `onSubmit` payload (the dialog's `onSubmit`
  signature becomes `{ type, title, binding }`).

### 5c. Container
`ct_ui/src/components/board/BindMetricDialogContainer.tsx` — pass `type` from the
dialog's submit into `useBindCard` (`{ cardId, type, title, binding }`).

### 5d. No `CardBody` change
Routing keys off the persisted `card.type`; after the PATCH + boards refetch the
card renders through the correct live wrapper automatically.

## 6. Data flow

```
Connect dialog: pick Chart type (drives Group by) + metric + window + title [+ dimension]
  → PATCH /cards/{id} { type, title, metric_binding }
      → handler: if type changed → card.type = type; card.data = BLANK_DATA[type]
      → metric_binding applied
  → boards refetch → CardBody routes by new card.type → live wrapper renders
Disconnect later → binding cleared → static render uses the blank data of the new type
```

## 7. Edge cases

- **Bar/Donut require a dimension** — the existing Connect gate (Slice 6) blocks
  until a Group by is chosen; now driven by `chartType`. Switching to Bar disables
  Connect until a dimension is picked; switching to KPI/Line re-enables it.
- **`group_by` cleared on switch to KPI/Line** — the dialog already omits
  `group_by` from the submitted binding when `!needsGroup`.
- **Opening Connect on a `table`/`form` card** — the selector clamps the initial
  `chartType` to `'kpi'`; submitting converts the card to a real chart (an explicit
  user choice).
- **Disconnect after a type change** — `card.data` is the new type's blank →
  renders a clean empty chart of that type.
- **Unchanged type** — handler leaves `card.data` intact (no reset).

## 8. Testing

**ct_api**
- `PATCH /cards/{id}` with `type:"bar"` sets `card.type` and resets `card.data` to
  `BLANK_DATA["bar"]`; the response reflects both.
- `PATCH` with the same `type` as current leaves `card.data` unchanged.
- `PATCH` with `type` omitted leaves type/data unchanged.
- `PATCH` with an invalid `type` (e.g. `"pie"`) → 422.
- `BLANK_DATA` has entries for `kpi`, `line`, `bar`, `donut`.
- `LIBRARY` still contains the (relabeled) blank card item.

**ct_ui**
- `BindMetricDialog` renders the Chart type selector seeded from `card.type`.
- Choosing **Bar** reveals the Group by picker and disables Connect until a
  dimension is set; choosing **KPI** hides it.
- The submit payload includes `type` and, for kpi/line, omits `group_by`.
- `bindCard` includes `type` in the PATCH body (exercised via the dialog/container
  flow or a direct api test).

## 9. Out of scope (later)

- Switching **to** `table` (not live until the table slice).
- A standalone "change chart type" card-menu action (the dialog covers it).
- Changing a card's type without binding a metric (type changes go through the
  Connect flow).

> Note (not a task): the card header icon already derives from `card.type`
> (`CardShell` `TYPE_ICON`), so it updates automatically when the type changes.
