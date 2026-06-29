# Chart-Type Control Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a user choose/change a card's chart type (KPI/Line/Bar/Donut) from the Connect-to-metric dialog, persisted alongside the binding.

**Architecture:** `CardUpdate` gains an optional `type`; the card-update handler applies it and resets `card.data` to a per-type blank. The bind dialog adds a "Chart type" selector that drives the existing Group-by picker and includes `type` in the one PATCH it already sends. `CardBody` routing is unchanged (it keys off the persisted `card.type`).

**Tech Stack:** FastAPI + Pydantic v2 (ct_api); React 19 + TypeScript + Vitest (ct_ui).

## Global Constraints

- Python 3.12 hints; Pydantic v2; React 19 + TS. snake_case wire shape; no camelCase aliases.
- Switchable types are exactly `kpi | line | bar | donut` (table/form excluded from the switch).
- On a type change, the handler resets `card.data` to `seed.BLANK_DATA[type]`; an unchanged or omitted `type` leaves `data` intact.
- `needsGroup` (Group-by picker + Connect gate) is driven by the SELECTED chart type, not `card.type`.
- One `PATCH /cards/{id}` carries `type` + `title` + `metric_binding`.
- Follow existing patterns (atlas route/schema, `apiClient`, TanStack Query hooks, dialog style).

---

### Task 1: Backend — `CardUpdate.type` + handler reset + `BLANK_DATA`

**Files:**
- Modify: `ct_api/app/schemas/atlas.py` (`CardUpdate`)
- Modify: `ct_api/app/atlas/seed.py` (`BLANK_DATA` map + relabel `blank_kpi`)
- Modify: `ct_api/app/api/routes/atlas_boards.py` (`update_card`)
- Test: `ct_api/tests/test_atlas_card_binding.py`, `ct_api/tests/test_atlas_seed.py`

**Interfaces:**
- Produces: `CardUpdate.type: Literal["kpi","line","bar","donut"] | None`; `seed.BLANK_DATA: dict[str, dict]`; `PATCH /cards/{id}` with a changed `type` sets `card.type` and `card.data = BLANK_DATA[type]`.

- [ ] **Step 1: Write the failing tests**

Append to `ct_api/tests/test_atlas_card_binding.py` (reuses the existing `_seed_board_with_kpi` helper, which seeds a `kpi` card `c1` with `data={"value": "1"}`):

```python
@pytest.mark.asyncio
async def test_patch_type_changes_type_and_resets_data(client, db_session):
    await _seed_board_with_kpi(db_session)
    resp = await client.patch("/api/v1/cards/c1", json={"type": "bar"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["type"] == "bar"
    assert body["data"] == {"labels": [], "values": []}


@pytest.mark.asyncio
async def test_patch_same_type_leaves_data(client, db_session):
    await _seed_board_with_kpi(db_session)
    resp = await client.patch("/api/v1/cards/c1", json={"type": "kpi"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"] == {"value": "1"}  # unchanged


@pytest.mark.asyncio
async def test_patch_type_omitted_leaves_data(client, db_session):
    await _seed_board_with_kpi(db_session)
    resp = await client.patch("/api/v1/cards/c1", json={"title": "Renamed"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"] == {"value": "1"}


@pytest.mark.asyncio
async def test_patch_invalid_type_422(client, db_session):
    await _seed_board_with_kpi(db_session)
    resp = await client.patch("/api/v1/cards/c1", json={"type": "pie"})
    assert resp.status_code == 422
```

Append to `ct_api/tests/test_atlas_seed.py`:

```python
def test_blank_data_has_chart_types():
    assert set(seed.BLANK_DATA) == {"kpi", "line", "bar", "donut"}
    assert seed.BLANK_DATA["bar"] == {"labels": [], "values": []}
    assert seed.BLANK_DATA["donut"] == {"segments": []}
    assert seed.BLANK_DATA["line"] == {"labels": [], "series": []}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_api && python -m pytest tests/test_atlas_card_binding.py tests/test_atlas_seed.py -v`
Expected: FAIL — `type` rejected/ignored; `seed.BLANK_DATA` missing.

- [ ] **Step 3: Add `CardUpdate.type`**

In `ct_api/app/schemas/atlas.py`, add to `CardUpdate` (the `Literal` import already exists for `MetricBinding.good`):

```python
    type: Literal["kpi", "line", "bar", "donut"] | None = None
```

- [ ] **Step 4: Add `BLANK_DATA` + relabel the blank card**

In `ct_api/app/atlas/seed.py`, add a module-level map (place it after `CARD_BUILDERS`):

```python
BLANK_DATA = {
    "kpi":   {"value": "—", "unit": "", "delta": 0, "deltaLabel": "",
              "spark": [0, 0, 0, 0, 0, 0, 0, 0], "good": "up", "foot": "Connect a metric"},
    "line":  {"labels": [], "series": []},
    "bar":   {"labels": [], "values": []},
    "donut": {"segments": []},
}
```

In the same file, relabel the `blank_kpi` `LIBRARY` item (key/type unchanged):

```python
        {"key": "blank_kpi", "label": "Blank card", "icon": "kpi", "desc": "Any chart · connect a metric"},
```

- [ ] **Step 5: Apply the type change in the handler**

In `ct_api/app/api/routes/atlas_boards.py`, in `update_card`, add the type-change block before the `metric_binding` handling (after the `span` block, before line 173's `if "metric_binding" ...`):

```python
    if data.type is not None and data.type != card.type:
        card.type = data.type
        card.data = seed.BLANK_DATA[data.type]
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `cd ct_api && python -m pytest tests/test_atlas_card_binding.py tests/test_atlas_seed.py -v`
Expected: PASS

- [ ] **Step 7: Run the full ct-api suite**

Run: `cd ct_api && python -m pytest -q`
Expected: PASS (no regressions)

- [ ] **Step 8: Commit**

```bash
git add ct_api/app/schemas/atlas.py ct_api/app/atlas/seed.py ct_api/app/api/routes/atlas_boards.py ct_api/tests/test_atlas_card_binding.py ct_api/tests/test_atlas_seed.py
git commit -m "feat(ct-api): card type change via PATCH + per-type blank data reset"
```

---

### Task 2: UI — chart-type selector in the dialog + type threading

**Files:**
- Modify: `ct_ui/src/api/atlas.ts` (`bindCard` carries `type`)
- Modify: `ct_ui/src/hooks/useMetrics.ts` (`useBindCard` vars carry `type`)
- Modify: `ct_ui/src/components/board/BindMetricDialog.tsx` (Chart type selector; `needsGroup` from state; `type` in submit)
- Modify: `ct_ui/src/components/board/BindMetricDialogContainer.tsx` (pass `type` through)
- Test: `ct_ui/src/components/board/BindMetricDialog.test.tsx`

**Interfaces:**
- Consumes: Task 1's `CardUpdate.type` (the PATCH accepts `type`).
- Produces: `BindMetricDialog`'s `onSubmit` payload becomes `{ type: string; title: string; binding: MetricBinding }`; `atlasApi.bindCard(cardId, { title?, type?, metric_binding })`; `useBindCard` mutation vars `{ cardId, type?, title?, binding }`.

- [ ] **Step 1: Write the failing tests**

Update + extend `ct_ui/src/components/board/BindMetricDialog.test.tsx`:

First, the existing `submits the binding payload` test asserts the exact `onSubmit` arg `{ title, binding }`; update it to include the new `type` field:

```ts
    expect(onSubmit).toHaveBeenCalledWith({
      type: 'kpi',
      title: 'Picks / hr',
      binding: { metric_id: 'picks_hr', window: '7d', bucket: '1d', good: 'up' },
    })
```

Then append two new tests:

```tsx
  it('renders the Chart type selector seeded from card.type', () => {
    const barCard = { ...card, type: 'bar' } as Card
    const ms = [{ id: 'picks_hr', display_name: 'Picks / hr', unit: '/hr', formula: 'picks_hr' }]
    const accsWithSrc = [{ id: 'picks_hr', display_name: 'P', type: 'SUM', event_sources: [{ event_type: 'Perform a Pick', field: 'Pick Qty' }] }]
    render(<BindMetricDialog card={barCard} metrics={ms} accumulators={accsWithSrc} eventTypeFields={{ 'Perform a Pick': ['Warehouse'] }}
      onSubmit={vi.fn()} onCreateMetric={vi.fn()} onClose={() => {}} />)
    expect((screen.getByLabelText('Chart type') as HTMLSelectElement).value).toBe('bar')
    expect(screen.getByLabelText('Group by')).toBeInTheDocument()
  })

  it('switching chart type to bar reveals Group by and includes type in payload', () => {
    const onSubmit = vi.fn()
    const ms = [{ id: 'picks_hr', display_name: 'Picks / hr', unit: '/hr', formula: 'picks_hr' }]
    const accsWithSrc = [{ id: 'picks_hr', display_name: 'P', type: 'SUM', event_sources: [{ event_type: 'Perform a Pick', field: 'Pick Qty' }] }]
    render(<BindMetricDialog card={card} metrics={ms} accumulators={accsWithSrc} eventTypeFields={{ 'Perform a Pick': ['Warehouse'] }}
      onSubmit={onSubmit} onCreateMetric={vi.fn()} onClose={() => {}} />)
    // kpi card: no Group by initially
    expect(screen.queryByLabelText('Group by')).toBeNull()
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks_hr' } })
    fireEvent.change(screen.getByLabelText('Chart type'), { target: { value: 'bar' } })
    expect(screen.getByLabelText('Group by')).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Group by'), { target: { value: 'Warehouse' } })
    fireEvent.click(screen.getByRole('button', { name: /connect/i }))
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({
      type: 'bar',
      binding: expect.objectContaining({ group_by: 'Warehouse' }),
    }))
  })
```

> The shared `accs`/`card`/`metrics` fixtures and `setup()` helper already exist in this file (Slices 4-6). The first new test uses a `kpi` `card` fixture; confirm the fixture's `card.type` is `'kpi'`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_ui && npx vitest run src/components/board/BindMetricDialog.test.tsx`
Expected: FAIL — no "Chart type" control; `onSubmit` payload lacks `type`.

- [ ] **Step 3: Add the selector + state to the dialog**

In `ct_ui/src/components/board/BindMetricDialog.tsx`:

Add a chart-type constant + state near the other `useState` calls (after the `groupBy` state, line ~39):

```tsx
  const CHART_TYPES = ['kpi', 'line', 'bar', 'donut'] as const
  type ChartType = (typeof CHART_TYPES)[number]
  const [chartType, setChartType] = useState<ChartType>(
    (CHART_TYPES as readonly string[]).includes(card.type) ? (card.type as ChartType) : 'kpi',
  )
```

Change `needsGroup` (line 51) from `card.type` to the state:

```tsx
  const needsGroup = chartType === 'bar' || chartType === 'donut'
```

Update the `onSubmit` prop type (line ~20) and the `connect()` call (line 91):

```tsx
  onSubmit: (p: { type: string; title: string; binding: MetricBinding }) => void
```
```tsx
    onSubmit({ type: chartType, title, binding })
```

Render the selector as the FIRST control in the dialog body (before the Metric control). Use the same `label`/`field`/`row` style objects already defined in the component:

```tsx
        <div style={row}>
          <label style={label} htmlFor="bm-charttype">Chart type</label>
          <select id="bm-charttype" aria-label="Chart type" style={field} value={chartType}
            onChange={(e) => setChartType(e.target.value as ChartType)}>
            <option value="kpi">KPI</option>
            <option value="line">Line</option>
            <option value="bar">Bar</option>
            <option value="donut">Donut</option>
          </select>
        </div>
```

- [ ] **Step 4: Thread `type` through the container + hook + api**

In `ct_ui/src/components/board/BindMetricDialogContainer.tsx`, update the `onSubmit` handler:

```tsx
      onSubmit={({ type, title, binding }: { type: string; title: string; binding: MetricBinding }) => {
        bindCard.mutate({ cardId: card.id, type, title, binding }, {
          onSuccess: () => { push('Metric connected', 'ok'); onClose() },
          onError: () => push('Could not connect metric', 'neutral'),
        })
      }}
```

In `ct_ui/src/hooks/useMetrics.ts`, update `useBindCard`'s mutation vars + call:

```ts
export function useBindCard() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ cardId, type, title, binding }: { cardId: string; type?: string; title?: string; binding: MetricBinding }) =>
      atlasApi.bindCard(cardId, { title, type, metric_binding: binding }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['boards'] }) },
  })
}
```

In `ct_ui/src/api/atlas.ts`, extend `bindCard`:

```ts
  bindCard: (cardId: string, patch: { title?: string; type?: string; metric_binding: MetricBinding }) =>
    apiClient.patch<Card>(`/cards/${cardId}`, patch),
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd ct_ui && npx vitest run src/components/board/BindMetricDialog.test.tsx`
Expected: PASS

- [ ] **Step 6: Run the full UI suite + production build**

Run: `cd ct_ui && npx vitest run`
Expected: PASS (existing dialog/board tests unaffected beyond the updated payload assertion)
Run: `cd ct_ui && npm run build`
Expected: SUCCESS (the production `tsc -b` + vite build is the real gate — must pass, not just `tsc --noEmit`)

- [ ] **Step 7: Commit**

```bash
git add ct_ui/src/api/atlas.ts ct_ui/src/hooks/useMetrics.ts ct_ui/src/components/board/BindMetricDialog.tsx ct_ui/src/components/board/BindMetricDialogContainer.tsx ct_ui/src/components/board/BindMetricDialog.test.tsx
git commit -m "feat(ct-ui): chart-type selector in bind dialog + type threading"
```

---

### Task 3: End-to-end smoke test (manual)

**Files:** none.

- [ ] **Step 1: Rebuild + start**

```bash
cd "C:/Users/Daryl Fisher/develop/ct"
docker compose up -d --build ct-api ct-ui
```

- [ ] **Step 2: Confirm the type change via API**

```bash
BOARD=$(curl -s http://localhost:8001/api/v1/boards | python -c "import sys,json; print(json.load(sys.stdin)[0]['id'])")
CARD=$(curl -s -X POST http://localhost:8001/api/v1/boards/$BOARD/cards -H 'Content-Type: application/json' -d '{"key":"blank_kpi"}' | python -c "import sys,json; print(json.load(sys.stdin)['id'])")
curl -s -X PATCH http://localhost:8001/api/v1/cards/$CARD -H 'Content-Type: application/json' \
  -d '{"type":"bar","title":"Picks by owner","metric_binding":{"metric_id":"smoke_picks","window":"7d","bucket":"1d","good":"up","group_by":"item_owner"}}' \
  | python -c "import sys,json; c=json.load(sys.stdin); print('type:',c['type'],'| data:',c['data'],'| binding:',c['metric_binding'])"
```
Expected: `type: bar`, `data: {'labels': [], 'values': []}`, binding with `group_by: item_owner`.

- [ ] **Step 3: Drive the UI**

Open http://localhost:5174. On a board:
1. **Add card → Blank card.**
2. **⋯ → Connect to metric.** In the dialog, change **Chart type** to **Bar** → the **Group by** dropdown appears.
3. Pick a metric (e.g. `smoke_picks`), a dimension (e.g. `item_owner`), Connect → the card renders as a live bar chart.
4. **⋯ → Edit metric**, switch Chart type to **Donut**, re-pick the dimension, Connect → it re-renders as a donut.
5. **⋯ → Disconnect** → the card shows a clean empty chart of the current type (not a broken render).

- [ ] **Step 4: Record the result**

Note the type switches worked, data reset on change, and disconnect rendered cleanly. No commit unless seed data changed.

---

## Self-Review

**1. Spec coverage**
- §3 control location (selector in dialog) → Task 2. ✓
- §3 types offered (kpi/line/bar/donut) → Task 2 selector options + Task 1 `Literal`. ✓
- §3 one PATCH with type+title+binding → Task 2 (dialog/container/hook/api) + Task 1 (handler accepts). ✓
- §4a `CardUpdate.type` Literal → Task 1. ✓
- §4b handler reset → Task 1. ✓
- §4c `BLANK_DATA` → Task 1. ✓
- §4d library relabel → Task 1. ✓
- §5a-c UI selector + threading → Task 2. ✓
- §5d no CardBody change → (none needed; routing keys off persisted type). ✓
- §7 edge cases (bar/donut gate, group_by cleared on kpi/line, clamp, disconnect blank, unchanged type) → Task 2 (`needsGroup` from state; existing `if (needsGroup && groupBy)` omits group_by; clamp in chartType init) + Task 1 (data reset, unchanged-type leaves data). ✓
- §8 testing → Tasks 1-2 tests + Task 3 smoke. ✓

**2. Placeholder scan:** No TBD/TODO; every code step has complete code; tests have real assertions.

**3. Type consistency:** `CardUpdate.type` (Task 1 Pydantic Literal) ↔ `bindCard` `type?: string` / `useBindCard` `type?` / dialog `onSubmit {type}` (Task 2) — all `type` as the four chart-type strings. `seed.BLANK_DATA[type]` (Task 1) keyed by the same four strings. The dialog's `onSubmit` signature change (`{type,title,binding}`) is matched in the container's destructure (Task 2). The existing `submits the binding payload` test assertion is updated to include `type` (Task 2 Step 1). `needsGroup` redefinition (Task 2) preserves the existing Group-by render + Connect gate that read it.

Note for the executor: Task 2 changes the dialog's `onSubmit` shape, so the container update (Step 4) must land in the same task to keep types consistent; the existing exact-match payload test is updated in Step 1. Run `npm run build` (not just `tsc --noEmit`) as the UI gate.
