# Metric Binding Editor + Inline Metric Creation — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let users connect/disconnect any dashboard card to a live metric — and create a metric inline over existing accumulators — entirely from the `ct_ui` dashboard, with no manual `PATCH`.

**Architecture:** A `BindMetricDialog` opened from the card ⋯ menu reads metrics + accumulators from `ct-api`, optionally creates a metric (`POST /metrics`, now formula-validated), and writes the card binding in one `PATCH /cards/{id}` (`title` + `metric_binding`). Bound KPI cards render live (colored by a per-binding `good` direction); bound non-KPI cards show an honest "coming soon" state; disconnect clears the binding via an explicit-null `PATCH`.

**Tech Stack:** FastAPI + async SQLAlchemy + Pydantic v2 (ct_api); React 19 + TypeScript + TanStack Query + Vitest (ct_ui).

## Global Constraints

- Python 3.12 modern type hints (`str | None`); Pydantic v2; async SQLAlchemy.
- Binding wire shape is snake_case on both ends: `{ metric_id, window, bucket, good }`; `good` ∈ `"up" | "down"` (default `"up"`). No camelCase aliases.
- Unbind = explicit `null` for `metric_binding` in a `PATCH`; detect via `model_fields_set` (omitted field leaves the binding untouched).
- Formula validation reuses `app.metrics.formula` (safe AST); referenced ids must be existing accumulators → `422`. Never `eval()` a raw string.
- Only KPI cards render live this slice; bound non-KPI cards render `CardComingSoon` (never silently show dummy data, never blocked from binding).
- The inline metric form composes **existing** accumulators only; it does not author accumulators.
- ClickHouse database is `ct_events`; a summed field must be a numeric (`Float64`) column — this is surfaced as form help text, not enforced by this slice.
- Follow existing patterns: ct_api route/schema style; ct_ui `apiClient`, TanStack Query hooks (`hooks/useBoards.ts`), `Modal`/`Popover`/`Button` primitives, `useToastStore`.

---

### Task 1: Backend — `good` on the binding + unbind path

**Files:**
- Modify: `ct_api/app/schemas/atlas.py` (`MetricBinding`)
- Modify: `ct_api/app/api/routes/atlas_boards.py:173-174` (`update_card`)
- Test: `ct_api/tests/test_atlas_card_binding.py`

**Interfaces:**
- Produces: `MetricBinding = { metric_id: str, window: str, bucket: str, good: Literal["up","down"] = "up" }`; `PATCH /cards/{id}` clears the binding when `metric_binding` is explicitly `null`.

- [ ] **Step 1: Write the failing tests**

Append to `ct_api/tests/test_atlas_card_binding.py`:

```python
@pytest.mark.asyncio
async def test_patch_metric_binding_null_clears_binding(client, db_session):
    await _seed_board_with_kpi(db_session)
    binding = {"metric_id": "pick_count", "window": "24h", "bucket": "1h"}
    await client.patch("/api/v1/cards/c1", json={"metric_binding": binding})
    resp = await client.patch("/api/v1/cards/c1", json={"metric_binding": None})
    assert resp.status_code == 200, resp.text
    assert resp.json()["metric_binding"] is None
    again = await client.get("/api/v1/boards")
    assert again.json()[0]["cards"][0]["metric_binding"] is None


@pytest.mark.asyncio
async def test_binding_good_roundtrips(client, db_session):
    await _seed_board_with_kpi(db_session)
    binding = {"metric_id": "pick_count", "window": "24h", "bucket": "1h", "good": "down"}
    resp = await client.patch("/api/v1/cards/c1", json={"metric_binding": binding})
    assert resp.status_code == 200, resp.text
    assert resp.json()["metric_binding"]["good"] == "down"


@pytest.mark.asyncio
async def test_binding_good_defaults_up(client, db_session):
    await _seed_board_with_kpi(db_session)
    binding = {"metric_id": "pick_count", "window": "24h", "bucket": "1h"}
    resp = await client.patch("/api/v1/cards/c1", json={"metric_binding": binding})
    assert resp.json()["metric_binding"]["good"] == "up"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_api && python -m pytest tests/test_atlas_card_binding.py -v`
Expected: FAIL — null-clear leaves the binding set (current `is not None` guard); `good` key absent.

- [ ] **Step 3: Add `good` to the schema**

In `ct_api/app/schemas/atlas.py`, change the import on line 2 and the `MetricBinding` model:

```python
from typing import Any, Literal
```
```python
class MetricBinding(BaseModel):
    metric_id: str
    window: str
    bucket: str
    good: Literal["up", "down"] = "up"
```

- [ ] **Step 4: Switch the handler to `model_fields_set`**

In `ct_api/app/api/routes/atlas_boards.py`, replace lines 173-174 in `update_card`:

```python
    if "metric_binding" in data.model_fields_set:
        card.metric_binding = data.metric_binding.model_dump() if data.metric_binding else None
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd ct_api && python -m pytest tests/test_atlas_card_binding.py -v`
Expected: PASS (original 3 + 3 new)

- [ ] **Step 6: Commit**

```bash
git add ct_api/app/schemas/atlas.py ct_api/app/api/routes/atlas_boards.py ct_api/tests/test_atlas_card_binding.py
git commit -m "feat(ct-api): binding good direction + unbind via explicit null"
```

---

### Task 2: Backend — formula validation + duplicate-id guard on metrics

**Files:**
- Modify: `ct_api/app/api/routes/metrics.py`
- Test: `ct_api/tests/test_metrics.py` (new)

**Interfaces:**
- Consumes: `app.metrics.formula.referenced_accumulator_ids` (exists), `app.models.accumulator.Accumulator`.
- Produces: `POST /metrics` and `PUT /metrics/{id}` reject (422) a formula that is unsafe or references a non-existent accumulator; `POST /metrics` rejects (409) a duplicate id.

- [ ] **Step 1: Write the failing tests**

Create `ct_api/tests/test_metrics.py`:

```python
import pytest
from app.models.accumulator import Accumulator


async def _seed_accumulator(db_session, acc_id="picks"):
    db_session.add(Accumulator(
        id=acc_id, display_name="Picks", type="COUNT",
        event_sources=[{"event_type": "Perform a Pick", "field": ""}], filter="", group_by=[],
    ))
    await db_session.commit()


@pytest.mark.asyncio
async def test_create_metric_valid_formula_201(client, db_session):
    await _seed_accumulator(db_session)
    resp = await client.post("/api/v1/metrics", json={
        "id": "picks_metric", "display_name": "Picks", "formula": "picks", "unit": ""})
    assert resp.status_code == 201, resp.text


@pytest.mark.asyncio
async def test_create_metric_unknown_accumulator_422(client, db_session):
    resp = await client.post("/api/v1/metrics", json={
        "id": "bad", "display_name": "Bad", "formula": "ghost / other", "unit": ""})
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_create_metric_unsafe_formula_422(client, db_session):
    resp = await client.post("/api/v1/metrics", json={
        "id": "bad2", "display_name": "Bad2", "formula": "__import__('os')", "unit": ""})
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_create_metric_duplicate_id_409(client, db_session):
    await _seed_accumulator(db_session)
    body = {"id": "dup", "display_name": "Dup", "formula": "picks", "unit": ""}
    assert (await client.post("/api/v1/metrics", json=body)).status_code == 201
    assert (await client.post("/api/v1/metrics", json=body)).status_code == 409


@pytest.mark.asyncio
async def test_update_metric_formula_validated_422(client, db_session):
    await _seed_accumulator(db_session)
    await client.post("/api/v1/metrics", json={
        "id": "m", "display_name": "M", "formula": "picks", "unit": ""})
    resp = await client.put("/api/v1/metrics/m", json={"formula": "ghost"})
    assert resp.status_code == 422
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_api && python -m pytest tests/test_metrics.py -v`
Expected: FAIL — no validation (unknown/unsafe currently 201; duplicate currently 500).

- [ ] **Step 3: Add the validation helper and wire it in**

In `ct_api/app/api/routes/metrics.py`, add imports near the top (after the existing imports):

```python
from app.models.accumulator import Accumulator
from app.metrics.formula import referenced_accumulator_ids, FormulaError
```

Add this helper above `create_metric`:

```python
async def _validate_formula(db: AsyncSession, formula: str):
    try:
        ids = referenced_accumulator_ids(formula)
    except FormulaError as e:
        raise HTTPException(422, f"Invalid formula: {e}")
    if ids:
        rows = (await db.execute(select(Accumulator.id).where(Accumulator.id.in_(ids)))).scalars().all()
        missing = ids - set(rows)
        if missing:
            raise HTTPException(422, f"Formula references unknown accumulators: {sorted(missing)}")
```

In `create_metric`, before constructing the model (before `m = Metric(**dump)`):

```python
    await _validate_formula(db, data.formula)
    existing = (await db.execute(select(Metric).where(Metric.id == data.id))).scalar_one_or_none()
    if existing:
        raise HTTPException(409, f"A metric with id {data.id!r} already exists")
```

In `update_metric`, after computing `update_data` and before the `for key, value` loop:

```python
    if "formula" in update_data:
        await _validate_formula(db, update_data["formula"])
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd ct_api && python -m pytest tests/test_metrics.py -v`
Expected: PASS (5)

- [ ] **Step 5: Run the full ct-api suite**

Run: `cd ct_api && python -m pytest -q`
Expected: PASS (no regressions)

- [ ] **Step 6: Commit**

```bash
git add ct_api/app/api/routes/metrics.py ct_api/tests/test_metrics.py
git commit -m "feat(ct-api): validate metric formula + reject duplicate id"
```

---

### Task 3: Backend — `blank_kpi` library entry

**Files:**
- Modify: `ct_api/app/atlas/seed.py` (`CARD_BUILDERS` + `LIBRARY`)
- Test: `ct_api/tests/test_atlas_seed.py`

**Interfaces:**
- Produces: a `blank_kpi` card preset, instantiable via `seed.instantiate("blank_kpi")` and present in `GET /library`.

- [ ] **Step 1: Write the failing tests**

Append to `ct_api/tests/test_atlas_seed.py` (match the file's existing import style — it already imports `seed`):

```python
def test_blank_kpi_builder_present():
    spec = seed.instantiate("blank_kpi")
    assert spec["type"] == "kpi"
    assert "data" in spec


import pytest
from httpx import ASGITransport, AsyncClient
from app.main import app


@pytest.mark.asyncio
async def test_blank_kpi_in_library(client):
    resp = await client.get("/api/v1/library")
    assert resp.status_code == 200
    keys = [it["key"] for group in resp.json() for it in group["items"]]
    assert "blank_kpi" in keys
```

> If `test_atlas_seed.py` already imports `pytest`/`client`, drop the duplicate imports — keep the two test functions.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_api && python -m pytest tests/test_atlas_seed.py -v`
Expected: FAIL — `KeyError: 'blank_kpi'` / key absent from library.

- [ ] **Step 3: Add the builder and library item**

In `ct_api/app/atlas/seed.py`, add to the `CARD_BUILDERS` dict (alongside the other kpi builders):

```python
    "blank_kpi": lambda: {
        "type": "kpi", "span": 1, "title": "New KPI", "icon": "kpi",
        "data": {"value": "—", "unit": "", "delta": 0, "deltaLabel": "",
                 "spark": [0, 0, 0, 0, 0, 0, 0, 0], "good": "up", "foot": "Connect a metric"}},
```

Read the `LIBRARY` definition in the same file and add this item to the most fitting group (e.g. the KPIs/metrics group; if unsure, the first group):

```python
        {"key": "blank_kpi", "label": "Blank KPI", "icon": "kpi",
         "desc": "An empty KPI to connect to a live metric"},
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd ct_api && python -m pytest tests/test_atlas_seed.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add ct_api/app/atlas/seed.py ct_api/tests/test_atlas_seed.py
git commit -m "feat(ct-api): blank KPI library entry for the bind-then-connect flow"
```

---

### Task 4: UI — types, mapper direction, window presets, API client, hooks

**Files:**
- Modify: `ct_ui/src/types/card.ts` (`MetricBinding` gains `good`)
- Modify: `ct_ui/src/lib/metricCard.ts` (`metricValueToKpi` gains `good`)
- Create: `ct_ui/src/lib/windowPresets.ts`
- Create: `ct_ui/src/lib/slug.ts`
- Modify: `ct_ui/src/api/metrics.ts` (add `listMetrics`, `createMetric`)
- Create: `ct_ui/src/api/accumulators.ts`
- Modify: `ct_ui/src/api/atlas.ts` (add `bindCard`, `unbindCard`)
- Create: `ct_ui/src/hooks/useMetrics.ts`
- Test: `ct_ui/src/lib/windowPresets.test.ts`, `ct_ui/src/lib/slug.test.ts`, `ct_ui/src/lib/metricCard.test.ts` (extend)

**Interfaces:**
- Produces:
  - `MetricBinding = { metric_id, window, bucket, good?: 'up' | 'down' }`
  - `metricValueToKpi(mv: MetricValue, good?: 'up' | 'down'): KpiData`
  - `WINDOW_PRESETS: { label, window, bucket }[]`, `isValidCustomWindow(window: string, bucket: string): boolean`
  - `slugify(name: string): string`
  - `MetricSummary = { id, display_name, unit, formula }`, `listMetrics()`, `createMetric(body)`
  - `AccumulatorSummary = { id, display_name, type }`, `listAccumulators()`
  - `atlasApi.bindCard(cardId, { title?, metric_binding })`, `atlasApi.unbindCard(cardId)`
  - hooks: `useMetrics()`, `useAccumulators()`, `useCreateMetric()`, `useBindCard()`, `useUnbindCard()`

- [ ] **Step 1: Write the failing tests**

Create `ct_ui/src/lib/windowPresets.test.ts`:

```ts
import { describe, it, expect } from 'vitest'
import { WINDOW_PRESETS, isValidCustomWindow } from './windowPresets'

describe('windowPresets', () => {
  it('exposes the preset pairs', () => {
    expect(WINDOW_PRESETS.map((p) => p.window)).toEqual(['24h', '48h', '7d', '30d'])
    expect(WINDOW_PRESETS.every((p) => p.label && p.bucket)).toBe(true)
  })

  it('accepts a window that is a positive multiple of the bucket', () => {
    expect(isValidCustomWindow('24h', '1h')).toBe(true)
    expect(isValidCustomWindow('7d', '1d')).toBe(true)
    expect(isValidCustomWindow('48h', '6h')).toBe(true)
  })

  it('rejects non-multiples, zero, and unparseable input', () => {
    expect(isValidCustomWindow('24h', '5h')).toBe(false)
    expect(isValidCustomWindow('0h', '1h')).toBe(false)
    expect(isValidCustomWindow('banana', '1h')).toBe(false)
    expect(isValidCustomWindow('24h', '0h')).toBe(false)
  })
})
```

Create `ct_ui/src/lib/slug.test.ts`:

```ts
import { describe, it, expect } from 'vitest'
import { slugify } from './slug'

describe('slugify', () => {
  it('lowercases and collapses non-alphanumerics to underscores', () => {
    expect(slugify('Picks per Hour')).toBe('picks_per_hour')
    expect(slugify('  Weight / Qty  ')).toBe('weight_qty')
    expect(slugify('A--B')).toBe('a_b')
  })
})
```

Extend `ct_ui/src/lib/metricCard.test.ts` with:

```ts
  it('uses the supplied direction', () => {
    const k = metricValueToKpi(mv, 'down')
    expect(k.good).toBe('down')
  })
  it('defaults direction to up', () => {
    expect(metricValueToKpi(mv).good).toBe('up')
  })
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_ui && npx vitest run src/lib/windowPresets.test.ts src/lib/slug.test.ts src/lib/metricCard.test.ts`
Expected: FAIL — modules missing / `good` param unsupported.

- [ ] **Step 3: Implement the libs, types, mapper**

Create `ct_ui/src/lib/windowPresets.ts`:

```ts
export interface WindowOption { label: string; window: string; bucket: string }

export const WINDOW_PRESETS: WindowOption[] = [
  { label: 'Last 24h · hourly', window: '24h', bucket: '1h' },
  { label: 'Last 48h · hourly', window: '48h', bucket: '1h' },
  { label: 'Last 7d · daily', window: '7d', bucket: '1d' },
  { label: 'Last 30d · daily', window: '30d', bucket: '1d' },
]

const UNIT_SECONDS: Record<string, number> = { h: 3600, d: 86400 }

function toSeconds(s: string): number | null {
  const m = /^(\d+)([hd])$/.exec(s.trim())
  if (!m) return null
  return Number(m[1]) * UNIT_SECONDS[m[2]]
}

export function isValidCustomWindow(window: string, bucket: string): boolean {
  const w = toSeconds(window)
  const b = toSeconds(bucket)
  if (w === null || b === null) return false
  if (w <= 0 || b <= 0) return false
  return w % b === 0
}
```

Create `ct_ui/src/lib/slug.ts`:

```ts
export function slugify(name: string): string {
  return name.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '')
}
```

In `ct_ui/src/types/card.ts`, change `MetricBinding`:

```ts
export interface MetricBinding { metric_id: string; window: string; bucket: string; good?: 'up' | 'down' }
```

In `ct_ui/src/lib/metricCard.ts`, change the signature and the `good` line:

```ts
export function metricValueToKpi(mv: MetricValue, good: 'up' | 'down' = 'up'): KpiData {
  return {
    value: mv.value === null ? '–' : String(mv.value),
    unit: mv.unit,
    delta: mv.delta ?? 0,
    deltaLabel: mv.delta_label,
    spark: mv.spark.map((x) => x ?? 0),
    good,
    foot: mv.display_name,
  }
}
```

- [ ] **Step 4: Run the lib tests to verify they pass**

Run: `cd ct_ui && npx vitest run src/lib/windowPresets.test.ts src/lib/slug.test.ts src/lib/metricCard.test.ts`
Expected: PASS

- [ ] **Step 5: Add API client functions + hooks (supporting code for Tasks 6-7)**

In `ct_ui/src/api/metrics.ts`, add:

```ts
export interface MetricSummary { id: string; display_name: string; unit: string; formula: string }
export interface NewMetric { id: string; display_name: string; formula: string; unit: string }

export function listMetrics(): Promise<MetricSummary[]> {
  return apiClient.get<MetricSummary[]>('/metrics')
}
export function createMetric(body: NewMetric): Promise<MetricSummary> {
  return apiClient.post<MetricSummary>('/metrics', body)
}
```

Create `ct_ui/src/api/accumulators.ts`:

```ts
import { apiClient } from '../lib/api'

export interface AccumulatorSummary { id: string; display_name: string; type: string }

export function listAccumulators(): Promise<AccumulatorSummary[]> {
  return apiClient.get<AccumulatorSummary[]>('/accumulators')
}
```

In `ct_ui/src/api/atlas.ts`, add to the `atlasApi` object (after `refreshCard`) — import `MetricBinding`:

```ts
  bindCard: (cardId: string, patch: { title?: string; metric_binding: MetricBinding }) =>
    apiClient.patch<Card>(`/cards/${cardId}`, patch),
  unbindCard: (cardId: string) =>
    apiClient.patch<Card>(`/cards/${cardId}`, { metric_binding: null }),
```

Add to the existing `import type { ... } from '../types/card'` line: `MetricBinding`.

Create `ct_ui/src/hooks/useMetrics.ts`:

```ts
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { listMetrics, createMetric, type NewMetric } from '../api/metrics'
import { listAccumulators } from '../api/accumulators'
import { atlasApi } from '../api/atlas'
import type { MetricBinding } from '../types/card'

export function useMetrics() {
  return useQuery({ queryKey: ['metrics'], queryFn: listMetrics })
}
export function useAccumulators() {
  return useQuery({ queryKey: ['accumulators'], queryFn: listAccumulators })
}
export function useCreateMetric() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (m: NewMetric) => createMetric(m),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['metrics'] }) },
  })
}
export function useBindCard() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ cardId, title, binding }: { cardId: string; title?: string; binding: MetricBinding }) =>
      atlasApi.bindCard(cardId, { title, metric_binding: binding }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['boards'] }) },
  })
}
export function useUnbindCard() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (cardId: string) => atlasApi.unbindCard(cardId),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['boards'] }) },
  })
}
```

- [ ] **Step 6: Verify TypeScript compiles**

Run: `cd ct_ui && npx tsc --noEmit`
Expected: clean (no errors)

- [ ] **Step 7: Commit**

```bash
git add ct_ui/src/types/card.ts ct_ui/src/lib/metricCard.ts ct_ui/src/lib/windowPresets.ts ct_ui/src/lib/slug.ts ct_ui/src/lib/windowPresets.test.ts ct_ui/src/lib/slug.test.ts ct_ui/src/lib/metricCard.test.ts ct_ui/src/api/metrics.ts ct_ui/src/api/accumulators.ts ct_ui/src/api/atlas.ts ct_ui/src/hooks/useMetrics.ts
git commit -m "feat(ct-ui): binding direction, window presets, metrics/accumulators api + hooks"
```

---

### Task 5: UI — `CardComingSoon` + `CardBody` rendering states

**Files:**
- Create: `ct_ui/src/components/cards/CardComingSoon.tsx`
- Modify: `ct_ui/src/components/cards/CardBody.tsx`
- Modify: `ct_ui/src/components/cards/KpiCardLive.tsx` (pass `good`)
- Test: `ct_ui/src/components/cards/CardBody.test.tsx` (extend)

**Interfaces:**
- Consumes: `metricValueToKpi(mv, good)` (Task 4), `MetricBinding.good`.
- Produces: `CardComingSoon({ type, metricId })`; `CardBody` routes bound non-KPI cards to it.

- [ ] **Step 1: Write the failing tests**

Extend `ct_ui/src/components/cards/CardBody.test.tsx` (reuse its existing render setup; add a bound non-KPI case and an unbound case):

```ts
import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { CardBody } from './CardBody'
import type { Card } from '../../types/card'

function makeCard(over: Partial<Card>): Card {
  return {
    id: 'x', key: 'k', type: 'bar', title: 'T', span: 1, position: 0,
    data: { labels: ['a'], values: [1] }, ...over,
  } as Card
}

describe('CardBody binding states', () => {
  it('renders coming-soon for a bound non-KPI card', () => {
    render(<CardBody card={makeCard({ type: 'bar', metric_binding: { metric_id: 'm', window: '24h', bucket: '1h' } })} />)
    expect(screen.getByTestId('card-coming-soon')).toBeInTheDocument()
  })

  it('renders the static card when unbound', () => {
    render(<CardBody card={makeCard({ type: 'bar' })} />)
    expect(screen.queryByTestId('card-coming-soon')).toBeNull()
  })
})
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_ui && npx vitest run src/components/cards/CardBody.test.tsx`
Expected: FAIL — no `card-coming-soon` element.

- [ ] **Step 3: Implement `CardComingSoon` and route to it**

Create `ct_ui/src/components/cards/CardComingSoon.tsx`:

```tsx
import { Icon } from '../ui/Icon'

export function CardComingSoon({ type, metricId }: { type: string; metricId: string }) {
  return (
    <div data-testid="card-coming-soon" style={{
      height: '100%', display: 'flex', flexDirection: 'column', alignItems: 'center',
      justifyContent: 'center', gap: 6, textAlign: 'center', color: 'var(--text-soft)', padding: 12,
    }}>
      <span style={{ color: 'var(--accent)', display: 'inline-flex', alignItems: 'center', gap: 6, fontWeight: 600, fontSize: 13 }}>
        <Icon name="link" size={14} stroke={2} />Live data connected
      </span>
      <div style={{ fontSize: 12, color: 'var(--text-faint)' }}>{type} rendering coming soon</div>
      <div style={{ fontSize: 11, fontFamily: 'var(--mono, monospace)', color: 'var(--text-faint)' }}>metric: {metricId}</div>
    </div>
  )
}
```

> If the `Icon` set has no `link` glyph, use `name="kpi"` — verify against `ui/Icon.tsx` and pick an existing glyph.

In `ct_ui/src/components/cards/CardBody.tsx`, add the import and a guard at the top of the function (before the `switch`):

```tsx
import { CardComingSoon } from './CardComingSoon'
```
```tsx
  if (card.metric_binding && card.type !== 'kpi') {
    return <CardComingSoon type={card.type} metricId={card.metric_binding.metric_id} />
  }
```

In `ct_ui/src/components/cards/KpiCardLive.tsx`, pass the direction — change the success return:

```tsx
  return <KpiCard data={metricValueToKpi(data, binding.good)} />
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd ct_ui && npx vitest run src/components/cards/CardBody.test.tsx src/components/cards/KpiCardLive.test.tsx`
Expected: PASS

- [ ] **Step 5: Verify TypeScript compiles**

Run: `cd ct_ui && npx tsc --noEmit`
Expected: clean

- [ ] **Step 6: Commit**

```bash
git add ct_ui/src/components/cards/CardComingSoon.tsx ct_ui/src/components/cards/CardBody.tsx ct_ui/src/components/cards/KpiCardLive.tsx ct_ui/src/components/cards/CardBody.test.tsx
git commit -m "feat(ct-ui): coming-soon state for bound non-KPI cards + KPI direction"
```

---

### Task 6: UI — `BindMetricDialog` (presentational, incl. inline create)

**Files:**
- Create: `ct_ui/src/components/board/BindMetricDialog.tsx`
- Test: `ct_ui/src/components/board/BindMetricDialog.test.tsx`

**Interfaces:**
- Consumes: `Modal` (`ui/Modal`), `Button` (`ui/Button`), `WINDOW_PRESETS`/`isValidCustomWindow` (Task 4), `slugify` (Task 4), `MetricSummary`/`AccumulatorSummary` types (Task 4), `MetricBinding`/`Card` types.
- Produces:
  `BindMetricDialog({ card, metrics, accumulators, onSubmit, onCreateMetric, onClose, busy?, error? })` where
  `onSubmit(p: { title: string; binding: MetricBinding }): void` and
  `onCreateMetric(m: { id; display_name; formula; unit }): Promise<MetricSummary>`.

- [ ] **Step 1: Write the failing tests**

Create `ct_ui/src/components/board/BindMetricDialog.test.tsx`:

```tsx
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { BindMetricDialog } from './BindMetricDialog'
import type { Card } from '../../types/card'
import type { MetricSummary } from '../../api/metrics'
import type { AccumulatorSummary } from '../../api/accumulators'

const card = { id: 'c1', key: 'k', type: 'kpi', title: 'Old title', span: 1, position: 0, data: {} } as Card
const metrics: MetricSummary[] = [{ id: 'picks_hr', display_name: 'Picks / hr', unit: '/hr', formula: 'a/b' }]
const accs: AccumulatorSummary[] = [{ id: 'a', display_name: 'A', type: 'SUM' }, { id: 'b', display_name: 'B', type: 'SUM' }]

function setup(props = {}) {
  const onSubmit = vi.fn()
  const onCreateMetric = vi.fn()
  render(<BindMetricDialog card={card} metrics={metrics} accumulators={accs}
    onSubmit={onSubmit} onCreateMetric={onCreateMetric} onClose={() => {}} {...props} />)
  return { onSubmit, onCreateMetric }
}

describe('BindMetricDialog', () => {
  it('lists existing metrics and autofills the title on select', () => {
    setup()
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks_hr' } })
    expect((screen.getByLabelText('Title') as HTMLInputElement).value).toBe('Picks / hr')
  })

  it('submits the binding payload', () => {
    const { onSubmit } = setup()
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks_hr' } })
    fireEvent.change(screen.getByLabelText('Window'), { target: { value: '7d' } })
    fireEvent.click(screen.getByRole('button', { name: /connect/i }))
    expect(onSubmit).toHaveBeenCalledWith({
      title: 'Picks / hr',
      binding: { metric_id: 'picks_hr', window: '7d', bucket: '1d', good: 'up' },
    })
  })

  it('blocks an invalid custom window', () => {
    setup()
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks_hr' } })
    fireEvent.change(screen.getByLabelText('Window'), { target: { value: 'custom' } })
    fireEvent.change(screen.getByLabelText('Custom window'), { target: { value: '24h' } })
    fireEvent.change(screen.getByLabelText('Custom bucket'), { target: { value: '5h' } })
    expect(screen.getByRole('button', { name: /connect/i })).toBeDisabled()
  })

  it('creates a metric inline and selects it', async () => {
    const created: MetricSummary = { id: 'new_m', display_name: 'New M', unit: '', formula: 'a' }
    const onCreateMetric = vi.fn().mockResolvedValue(created)
    setup({ onCreateMetric })
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: '__new__' } })
    fireEvent.change(screen.getByLabelText('New metric name'), { target: { value: 'New M' } })
    fireEvent.change(screen.getByLabelText('Formula'), { target: { value: 'a' } })
    fireEvent.click(screen.getByRole('button', { name: /create metric/i }))
    expect(onCreateMetric).toHaveBeenCalledWith({ id: 'new_m', display_name: 'New M', formula: 'a', unit: '' })
    await waitFor(() => expect((screen.getByLabelText('Metric') as HTMLSelectElement).value).toBe('new_m'))
  })
})
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_ui && npx vitest run src/components/board/BindMetricDialog.test.tsx`
Expected: FAIL — module missing.

- [ ] **Step 3: Implement the dialog**

Create `ct_ui/src/components/board/BindMetricDialog.tsx`:

```tsx
import { useState } from 'react'
import { Modal } from '../ui/Modal'
import { Button } from '../ui/Button'
import { WINDOW_PRESETS, isValidCustomWindow } from '../../lib/windowPresets'
import { slugify } from '../../lib/slug'
import type { Card, MetricBinding } from '../../types/card'
import type { MetricSummary, NewMetric } from '../../api/metrics'
import type { AccumulatorSummary } from '../../api/accumulators'

const NEW = '__new__'

export function BindMetricDialog({
  card, metrics, accumulators, onSubmit, onCreateMetric, onClose, busy = false, error = null,
}: {
  card: Card
  metrics: MetricSummary[]
  accumulators: AccumulatorSummary[]
  onSubmit: (p: { title: string; binding: MetricBinding }) => void
  onCreateMetric: (m: NewMetric) => Promise<MetricSummary>
  onClose: () => void
  busy?: boolean
  error?: string | null
}) {
  const existing = card.metric_binding ?? null
  const [metricId, setMetricId] = useState(existing?.metric_id ?? '')
  const [title, setTitle] = useState(card.title)
  const [good, setGood] = useState<'up' | 'down'>(existing?.good ?? 'up')
  const [preset, setPreset] = useState(existing ? 'custom' : WINDOW_PRESETS[0].window)
  const [cw, setCw] = useState(existing?.window ?? '12h')
  const [cb, setCb] = useState(existing?.bucket ?? '1h')

  // inline-create state
  const [newName, setNewName] = useState('')
  const [newFormula, setNewFormula] = useState('')
  const [newUnit, setNewUnit] = useState('')
  const [createErr, setCreateErr] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)

  const isNew = metricId === NEW
  const isCustom = preset === 'custom'
  const customOk = !isCustom || isValidCustomWindow(cw, cb)
  const canConnect = !isNew && metricId !== '' && customOk && !busy

  function selectMetric(id: string) {
    setMetricId(id)
    const m = metrics.find((x) => x.id === id)
    if (m) setTitle(m.display_name)
  }

  async function doCreate() {
    setCreateErr(null)
    setCreating(true)
    try {
      const m = await onCreateMetric({
        id: slugify(newName), display_name: newName, formula: newFormula, unit: newUnit,
      })
      selectMetric(m.id)
    } catch (e) {
      setCreateErr(e instanceof Error ? e.message : 'Could not create metric')
    } finally {
      setCreating(false)
    }
  }

  function connect() {
    const window = isCustom ? cw : preset
    const bucket = isCustom ? cb : (WINDOW_PRESETS.find((p) => p.window === preset)?.bucket ?? '1h')
    onSubmit({ title, binding: { metric_id: metricId, window, bucket, good } })
  }

  const label = { display: 'block', fontSize: 12, fontWeight: 600, color: 'var(--text-soft)', marginBottom: 4 }
  const field = { width: '100%', padding: '8px 10px', borderRadius: 8, border: '1px solid var(--border)', fontSize: 13 }
  const row = { marginBottom: 14 }

  return (
    <Modal open onClose={onClose} title="Connect to metric" subtitle={card.title}>
      <div style={{ minWidth: 360 }}>
        <div style={row}>
          <label style={label} htmlFor="bm-metric">Metric</label>
          <select id="bm-metric" aria-label="Metric" style={field} value={metricId}
            onChange={(e) => (e.target.value === NEW ? setMetricId(NEW) : selectMetric(e.target.value))}>
            <option value="" disabled>Choose a metric…</option>
            {metrics.map((m) => <option key={m.id} value={m.id}>{m.display_name}</option>)}
            <option value={NEW}>＋ Create new metric…</option>
          </select>
        </div>

        {isNew && (
          <div style={{ ...row, padding: 12, background: 'var(--accent-softer, #f3f6ff)', borderRadius: 10 }}>
            <div style={row}>
              <label style={label} htmlFor="bm-name">New metric name</label>
              <input id="bm-name" aria-label="New metric name" style={field} value={newName}
                onChange={(e) => setNewName(e.target.value)} />
            </div>
            <div style={row}>
              <label style={label} htmlFor="bm-formula">Formula</label>
              <input id="bm-formula" aria-label="Formula" style={field} value={newFormula}
                placeholder="e.g. weight_sum / qty_sum" onChange={(e) => setNewFormula(e.target.value)} />
              <div style={{ fontSize: 11, color: 'var(--text-faint)', marginTop: 5 }}>
                Accumulators: {accumulators.map((a) => a.id).join(', ') || '— none defined —'}
              </div>
            </div>
            <div style={row}>
              <label style={label} htmlFor="bm-unit">Unit</label>
              <input id="bm-unit" aria-label="Unit" style={field} value={newUnit}
                onChange={(e) => setNewUnit(e.target.value)} />
            </div>
            {createErr && <div style={{ color: 'var(--neg)', fontSize: 12, marginBottom: 8 }}>{createErr}</div>}
            <Button size="sm" disabled={creating || !newName || !newFormula} onClick={doCreate}>Create metric</Button>
          </div>
        )}

        <div style={row}>
          <label style={label} htmlFor="bm-window">Window</label>
          <select id="bm-window" aria-label="Window" style={field} value={preset}
            onChange={(e) => setPreset(e.target.value)}>
            {WINDOW_PRESETS.map((p) => <option key={p.window} value={p.window}>{p.label}</option>)}
            <option value="custom">Custom…</option>
          </select>
        </div>

        {isCustom && (
          <div style={{ ...row, display: 'flex', gap: 10 }}>
            <input aria-label="Custom window" style={field} value={cw} placeholder="window e.g. 12h"
              onChange={(e) => setCw(e.target.value)} />
            <input aria-label="Custom bucket" style={field} value={cb} placeholder="bucket e.g. 1h"
              onChange={(e) => setCb(e.target.value)} />
          </div>
        )}
        {isCustom && !customOk && (
          <div style={{ color: 'var(--neg)', fontSize: 12, marginTop: -8, marginBottom: 12 }}>
            Window must be a positive multiple of the bucket (units: h or d).
          </div>
        )}

        <div style={row}>
          <label style={label} htmlFor="bm-title">Title</label>
          <input id="bm-title" aria-label="Title" style={field} value={title}
            onChange={(e) => setTitle(e.target.value)} />
        </div>

        <div style={row}>
          <span style={label}>Good when</span>
          <div style={{ display: 'flex', gap: 8 }}>
            <Button size="sm" variant={good === 'up' ? 'primary' : 'outline'} onClick={() => setGood('up')}>↑ higher</Button>
            <Button size="sm" variant={good === 'down' ? 'primary' : 'outline'} onClick={() => setGood('down')}>↓ lower</Button>
          </div>
        </div>

        {error && <div style={{ color: 'var(--neg)', fontSize: 12, marginBottom: 10 }}>{error}</div>}

        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 6 }}>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button disabled={!canConnect} onClick={connect}>Connect</Button>
        </div>
      </div>
    </Modal>
  )
}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd ct_ui && npx vitest run src/components/board/BindMetricDialog.test.tsx`
Expected: PASS (4)

- [ ] **Step 5: Verify TypeScript compiles**

Run: `cd ct_ui && npx tsc --noEmit`
Expected: clean

- [ ] **Step 6: Commit**

```bash
git add ct_ui/src/components/board/BindMetricDialog.tsx ct_ui/src/components/board/BindMetricDialog.test.tsx
git commit -m "feat(ct-ui): BindMetricDialog with inline metric creation"
```

---

### Task 7: UI — menu wiring + Board/App integration

**Files:**
- Modify: `ct_ui/src/components/cards/CardShell.tsx` (menu entries)
- Modify: `ct_ui/src/components/board/SortableCard.tsx` (pass-through)
- Modify: `ct_ui/src/components/board/Board.tsx` (dialog state + container)
- Create: `ct_ui/src/components/board/BindMetricDialogContainer.tsx`
- Modify: `ct_ui/src/App.tsx` (pass `onUnbindCard`)
- Test: `ct_ui/src/components/cards/CardShell.test.tsx` (extend)

**Interfaces:**
- Consumes: `BindMetricDialog` (Task 6), `useMetrics`/`useAccumulators`/`useCreateMetric`/`useBindCard` (Task 4).
- Produces: `CardShell` gains `onConnect`/`onDisconnect`; `Board` gains `onUnbindCard`; the container wires hooks to the dialog.

- [ ] **Step 1: Write the failing tests**

Extend `ct_ui/src/components/cards/CardShell.test.tsx` (reuse its render helper; if it renders `CardShell` directly, add `onConnect`/`onDisconnect` no-op props):

```tsx
  it('shows Connect when unbound', () => {
    renderShell({ card: makeCard({ metric_binding: undefined }) })
    fireEvent.click(screen.getByLabelText('Card options'))
    expect(screen.getByText('Connect to metric…')).toBeInTheDocument()
    expect(screen.queryByText('Disconnect')).toBeNull()
  })

  it('shows Edit and Disconnect when bound', () => {
    renderShell({ card: makeCard({ metric_binding: { metric_id: 'm', window: '24h', bucket: '1h' } }) })
    fireEvent.click(screen.getByLabelText('Card options'))
    expect(screen.getByText('Edit metric…')).toBeInTheDocument()
    expect(screen.getByText('Disconnect')).toBeInTheDocument()
  })
```

> Match the file's existing helpers (`renderShell`/`makeCard`). If absent, render `CardShell` with the required props (`card`, `onExpand`, `onDuplicate`, `onRemove`, `onConnect`, `onDisconnect` as `vi.fn()`), and a `makeCard` like Task 5's.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_ui && npx vitest run src/components/cards/CardShell.test.tsx`
Expected: FAIL — menu items absent.

- [ ] **Step 3: Add menu entries to `CardShell`**

In `ct_ui/src/components/cards/CardShell.tsx`, add two props to the signature and destructure:

```tsx
  onExpand, onDuplicate, onRemove, onRefresh, onConnect, onDisconnect,
```
```tsx
  onConnect: () => void
  onDisconnect: () => void
```

In the `Popover` menu, insert before the divider/Remove:

```tsx
                {card.metric_binding ? (
                  <>
                    <button type="button" onClick={() => { setMenu(false); onConnect() }}><Icon name="link" size={15} />Edit metric…</button>
                    <button type="button" onClick={() => { setMenu(false); onDisconnect() }}><Icon name="unlink" size={15} />Disconnect</button>
                  </>
                ) : (
                  <button type="button" onClick={() => { setMenu(false); onConnect() }}><Icon name="link" size={15} />Connect to metric…</button>
                )}
```

> Use existing `Icon` glyphs — if `link`/`unlink` are absent in `ui/Icon.tsx`, substitute present glyphs (e.g. `kpi`).

- [ ] **Step 4: Thread the callbacks through `SortableCard` and `Board`; add the container**

In `ct_ui/src/components/board/SortableCard.tsx`, add `onConnect`/`onDisconnect` to the props type and pass them to `CardShell`:

```tsx
  onConnect, onDisconnect,
```
```tsx
  onConnect: () => void
  onDisconnect: () => void
```
```tsx
        onExpand={onExpand} onDuplicate={onDuplicate} onRemove={onRemove} onRefresh={onRefresh}
        onConnect={onConnect} onDisconnect={onDisconnect}
```

Create `ct_ui/src/components/board/BindMetricDialogContainer.tsx`:

```tsx
import { BindMetricDialog } from './BindMetricDialog'
import { useMetrics, useAccumulators, useCreateMetric, useBindCard } from '../../hooks/useMetrics'
import { useToastStore } from '../../store/toast'
import type { Card, MetricBinding } from '../../types/card'

export function BindMetricDialogContainer({ card, onClose }: { card: Card; onClose: () => void }) {
  const metricsQ = useMetrics()
  const accsQ = useAccumulators()
  const createMetric = useCreateMetric()
  const bindCard = useBindCard()
  const push = useToastStore((s) => s.push)

  return (
    <BindMetricDialog
      card={card}
      metrics={metricsQ.data ?? []}
      accumulators={accsQ.data ?? []}
      busy={bindCard.isPending}
      error={metricsQ.isError ? 'Could not load metrics' : null}
      onCreateMetric={(m) => createMetric.mutateAsync(m)}
      onSubmit={({ title, binding }: { title: string; binding: MetricBinding }) => {
        bindCard.mutate({ cardId: card.id, title, binding }, {
          onSuccess: () => { push('Metric connected', 'ok'); onClose() },
          onError: () => push('Could not connect metric', 'neutral'),
        })
      }}
      onClose={onClose}
    />
  )
}
```

In `ct_ui/src/components/board/Board.tsx`: add `onUnbindCard` to the props, a `connecting` state, the menu callbacks on `SortableCard`, and render the container. Specifically —

Props type gains:
```tsx
  onUnbindCard: (cardId: string) => void
```
State (near the other `useState`):
```tsx
  const [connecting, setConnecting] = useState<Card | null>(null)
```
On `<SortableCard>` add:
```tsx
                    onConnect={() => setConnecting(c)}
                    onDisconnect={() => { onUnbindCard(c.id); push('Metric disconnected', 'neutral') }}
```
Import and render the container next to `ExpandModal`:
```tsx
import { BindMetricDialogContainer } from './BindMetricDialogContainer'
```
```tsx
      {connecting && <BindMetricDialogContainer card={connecting} onClose={() => setConnecting(null)} />}
```

- [ ] **Step 5: Wire `onUnbindCard` from `App`**

In `ct_ui/src/App.tsx`: import `useUnbindCard`, instantiate it, and pass `onUnbindCard` to `<Board>`:

```tsx
import { useUnbindCard } from './hooks/useMetrics'
```
```tsx
  const unbindCard = useUnbindCard()
```
```tsx
            onUnbindCard={(id) => unbindCard.mutate(id, { onError: mutErr })}
```

- [ ] **Step 6: Run tests to verify they pass + full UI suite**

Run: `cd ct_ui && npx vitest run src/components/cards/CardShell.test.tsx`
Expected: PASS
Run: `cd ct_ui && npx vitest run && npx tsc --noEmit`
Expected: full suite PASS, tsc clean

- [ ] **Step 7: Commit**

```bash
git add ct_ui/src/components/cards/CardShell.tsx ct_ui/src/components/board/SortableCard.tsx ct_ui/src/components/board/Board.tsx ct_ui/src/components/board/BindMetricDialogContainer.tsx ct_ui/src/App.tsx ct_ui/src/components/cards/CardShell.test.tsx
git commit -m "feat(ct-ui): wire connect/edit/disconnect into the card menu"
```

---

### Task 8: End-to-end smoke test (manual)

Verify the full flow against the running stack. Not automated.

- [ ] **Step 1: Rebuild and start**

```bash
cd "C:/Users/Daryl Fisher/develop/ct"
docker compose up -d --build ct-api ct-ui
```

- [ ] **Step 2: Confirm formula validation**

```bash
curl -s -o /dev/null -w "%{http_code}\n" -X POST http://localhost:8001/api/v1/metrics \
  -H 'Content-Type: application/json' \
  -d '{"id":"x_bad","display_name":"Bad","formula":"ghost","unit":""}'
```
Expected: `422`.

- [ ] **Step 3: Drive the UI**

Open http://localhost:5174. On any board:
1. **Add card → Blank KPI** (new library entry).
2. On the new card, **⋯ → Connect to metric…**.
3. In the dialog, pick `smoke_picks` (from Slice 3) OR **＋ Create new metric…** with a formula over an existing accumulator; choose **Last 48h · hourly**; confirm the title autofills; pick a direction; **Connect**.
4. Confirm the KPI card shows the live value (e.g. `4` for `smoke_picks`).
5. Connect a metric to a **bar/line** card → confirm the **"live data connected · rendering coming soon"** state.
6. **⋯ → Disconnect** on the KPI card → confirm it reverts to its static data.

- [ ] **Step 4: Record the result**

Note the metric used, the observed value, and that connect / coming-soon / disconnect all behaved. No commit unless seed data changed.

---

## Self-Review

**1. Spec coverage**
- §3 entry point (⋯ menu, all types) → Task 7. ✓
- §3 bound non-KPI "coming soon" → Task 5. ✓
- §3 dialog fields (metric + window + title + direction) → Task 6. ✓
- §3 inline create over existing accumulators → Task 6 (+ accumulators list Task 4). ✓
- §3 window presets + custom → Task 4 (`windowPresets`) + Task 6 (UI). ✓
- §3 formula validation on create/update → Task 2. ✓
- §4a unbind via `model_fields_set` → Task 1. ✓
- §4b `good` on binding → Task 1 (backend) + Task 4 (type) + Task 5 (render). ✓
- §4c formula validation → Task 2. ✓ (also 409 duplicate id, needed for inline create UX).
- §4d `blank_kpi` → Task 3. ✓
- §5a api/hooks → Task 4. ✓
- §5b dialog → Task 6. ✓
- §5c menu wiring → Task 7. ✓
- §5d rendering states + `metricValueToKpi(good)` → Tasks 4/5. ✓
- §7 error handling → Task 6 (createErr/custom-window/error) + Task 7 (toasts). ✓
- §9 testing → each task's tests + Task 8 smoke. ✓

**2. Placeholder scan:** No TBD/TODO; every code step has complete code; every test step has real assertions. Two "verify the glyph exists" notes (Icon `link`/`unlink`) are concrete fallback instructions, not placeholders.

**3. Type consistency:** `MetricBinding` `{metric_id, window, bucket, good?}` is identical across Task 1 (Pydantic), Task 4 (TS), and consumers. `metricValueToKpi(mv, good)` defined in Task 4 and called in Task 5. `MetricSummary`/`AccumulatorSummary`/`NewMetric` defined in Task 4 and consumed in Tasks 6/7. `bindCard(cardId, {title, metric_binding})` / `unbindCard(cardId)` defined in Task 4, used by hooks (Task 4) and container (Task 7). `onConnect`/`onDisconnect` added in Task 7 across `CardShell`/`SortableCard`. Dialog `onSubmit`/`onCreateMetric` signatures match the container in Task 7. ✓

One cross-task note for the executor: Tasks 1-3 (ct_api) and 4-7 (ct_ui) are independent; within ct_ui, Task 4 must precede 5/6/7. Task 7's `CardShell`/`Board`/`SortableCard` tests may require small adjustments to those files' existing test render helpers — update them in Task 7.
