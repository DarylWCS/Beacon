# ct_ui Charts & Cards Implementation Plan (Plan 3 of 6)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the chart primitives (Sparkline, LineChart, BarChart, Donut), the per-type card renderers (KPI, Line, Bar, Donut, Table, Form), and the `CardShell` (header + hover drag handle + ⋯ menu + AI badge) — so any `Card` object renders faithfully, ready for the board to compose in Plan 4.

**Architecture:** Dependency-free SVG charts ported from the prototype's `charts.jsx`, reading colors from CSS vars so theming/accent retinting "just work". Card renderers wrap charts/tables/forms; a `CardBody` switch maps `card.type` → renderer; `CardShell` adds the chrome (drag handle, type-icon chip, title + AI badge, ⋯ menu) and reuses the Plan 2 `Popover`/`Icon`/`Pill`/toast primitives. Cards are typed via a `Card` union (matching the backend `CardResponse`), and `yfmt` is stored as a string token resolved through a formatter registry. No data fetching or dnd yet — `CardShell` takes callback props (`onExpand/onDuplicate/onRemove/onRefresh`) and optional `dragHandleProps`; Plan 4 supplies them.

**Tech Stack:** React 19, TypeScript, Vitest + @testing-library/react + jsdom (with a ResizeObserver stub). Builds on the Plan 2 foundation (`components/ui/*`, `store/toast`, `lib/cx`).

**Spec:** `docs/superpowers/specs/2026-06-09-ct-ui-atlas-ops-design.md` (§3 cards/charts via design doc `03-cards-and-charts.md`). Builds on Plan 2 (merged). Backend `CardResponse` shape (Plan 1) is the source of the `Card` type.

> **Source-of-fidelity files (read-only):** `Managers UI/design_handoff_atlas_ops/source/charts.jsx` (chart SVG), `.../source/cards.jsx` (card renderers + shell), `.../source/components.css` (`.opcard*`, `.drag-handle`, `.ai-chip`, `.tr-hover`), design doc `03-cards-and-charts.md`. All chart/card code in this plan is transcribed from those, with the deliberate improvements noted below.

---

## Decisions / improvements over the prototype

- **Gradient ids via `useId()`** (sanitized of colons) instead of `Math.random()` (Sparkline) and the hardcoded `"lc-fill"` (LineChart) — the prototype's ids collide when multiple charts render on one page.
- **Global toast store** (`useToastStore`) instead of threading an `onToast` prop through cards.
- **Reuse Plan 2 primitives:** `Pill` (KPI delta + table status), `Popover` + `.menu-pop` (CardShell ⋯ menu, with `triggerRef`), `Icon`, the toast store.
- **`yfmt` is a string token** (`usdK`/`divK1`/`plainK`) on the card data (matches the backend); a `lib/format.ts` registry resolves it to a `(v:number)=>string` formatter at render time.
- **CardShell drag** is dnd-agnostic: it renders the hover-revealed handle and spreads an optional `dragHandleProps` onto it + takes `isDragging`/`isDragOver` flags for styling. Plan 4 wires dnd-kit's `useSortable` into those props. (The prototype's native HTML5 DnD handlers are NOT ported.)
- **FormCard submit** validates required fields → success panel + toast; it does NOT call an API yet (Plan 4/later). The prototype's gnarly `submitLabel` string-munging is replaced by a clean `"Saved successfully"` toast.

## File Structure

**Create (under `ct_ui/src/`):**
- `types/card.ts` — `Card` union + per-type data interfaces (matches backend `CardResponse`)
- `lib/format.ts` — `formatterFor(token)` + `kpiDeltaSuffix(value, unit)`
- `components/charts/Sparkline.tsx`, `LineChart.tsx`, `BarChart.tsx`, `Donut.tsx`
- `components/cards/KpiCard.tsx`, `LineCard.tsx`, `BarCard.tsx`, `DonutCard.tsx`, `TableCard.tsx`, `FormCard.tsx`, `CardBody.tsx`, `CardShell.tsx`
- `components/cards/cards.css` — `.opcard*`, `.drag-handle`, `.ai-chip`, `.tr-hover` (ported)
- Tests beside each: `*.test.tsx`

**Modify:**
- `ct_ui/src/test/setup.ts` — add a `ResizeObserver` stub (jsdom lacks it; LineChart/BarChart need it)
- `ct_ui/src/index.css` — add `@import './components/cards/cards.css';`
- `ct_ui/src/App.tsx` — add a "cards" section to the gallery rendering one of each card type (visual check)

---

## Task 1: Card types + formatter registry

**Files:** create `ct_ui/src/types/card.ts`, `ct_ui/src/lib/format.ts`, `ct_ui/src/lib/format.test.ts`.

- [ ] **Step 1: Write the failing test** — `ct_ui/src/lib/format.test.ts`:
```ts
import { describe, it, expect } from 'vitest'
import { formatterFor, kpiDeltaSuffix } from './format'

describe('formatterFor', () => {
  it('maps known yfmt tokens', () => {
    expect(formatterFor('usdK')(280)).toBe('$280K')
    expect(formatterFor('divK1')(4200)).toBe('4.2K')
    expect(formatterFor('plainK')(428)).toBe('428K')
  })
  it('falls back to String() for unknown/missing tokens', () => {
    expect(formatterFor(undefined)(42)).toBe('42')
    expect(formatterFor('nope')(42)).toBe('42')
  })
})

describe('kpiDeltaSuffix', () => {
  it("returns 'pp' for percent or decimal values, '' otherwise", () => {
    expect(kpiDeltaSuffix('94.2', '%')).toBe('pp')   // decimal + percent
    expect(kpiDeltaSuffix('312', '')).toBe('')        // integer count
    expect(kpiDeltaSuffix('$4.82', 'M')).toBe('pp')   // decimal
    expect(kpiDeltaSuffix('97', '%')).toBe('pp')      // percent, no decimal
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/lib/format.test.ts`
Expected: FAIL — cannot resolve `./format`.

- [ ] **Step 3: Implement `ct_ui/src/types/card.ts`:**
```ts
export type CardType = 'kpi' | 'line' | 'bar' | 'donut' | 'table' | 'form'

export interface KpiData {
  value: string; unit: string; delta: number; deltaLabel: string
  spark: number[]; good: 'up' | 'down'; foot: string
}
export interface SeriesItem { name: string; values: number[]; accent?: boolean; dashed?: boolean }
export interface LineData { labels: (string | number)[]; series: SeriesItem[]; yfmt?: string; sparse?: boolean }
export interface BarData { labels: string[]; values: number[]; yfmt?: string; accent?: number }
export interface DonutSegment { name: string; value: number }
export interface DonutData { segments: DonutSegment[] }
export interface TableCol { k: string; label: string; align?: 'left' | 'right'; mono?: boolean; type?: 'pill' | 'spark' }
export interface TableData { cols: TableCol[]; rows: Record<string, unknown>[] }
export type FormFieldType = 'text' | 'number' | 'date' | 'textarea' | 'select' | 'segment'
export interface FormField { k: string; label: string; type: FormFieldType; placeholder?: string; req?: boolean; options?: string[] }
export interface FormData { submitLabel: string; fields: FormField[] }

export type CardData = KpiData | LineData | BarData | DonutData | TableData | FormData

export interface Card {
  id: string
  key: string
  type: CardType
  title: string
  subtitle?: string | null
  icon?: string | null
  span: 1 | 2
  position: number
  data: CardData
  /** set client-side when the assistant just added the card → plays card-land + AI badge once */
  _new?: boolean
}
```

- [ ] **Step 4: Implement `ct_ui/src/lib/format.ts`:**
```ts
export type YfmtToken = 'usdK' | 'divK1' | 'plainK'

const FORMATTERS: Record<YfmtToken, (v: number) => string> = {
  usdK: (v) => `$${v}K`,
  divK1: (v) => `${(v / 1000).toFixed(1)}K`,
  plainK: (v) => `${v}K`,
}

/** Resolve a yfmt string token (from card data) to a number formatter. Unknown/missing → String(). */
export function formatterFor(token?: string): (v: number) => string {
  if (token && token in FORMATTERS) return FORMATTERS[token as YfmtToken]
  return (v) => String(v)
}

/** KPI delta unit suffix: 'pp' for percentage or decimal values, '' for whole-number counts. */
export function kpiDeltaSuffix(value: string, unit: string): string {
  return unit === '%' || value.includes('.') ? 'pp' : ''
}
```

- [ ] **Step 5: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/lib/format.test.ts`
Expected: PASS (2 suites).

- [ ] **Step 6: Commit**
```bash
git add ct_ui/src/types/card.ts ct_ui/src/lib/format.ts ct_ui/src/lib/format.test.ts
git commit -m "feat(ct_ui): Card types + yfmt formatter registry"
```

---

## Task 2: ResizeObserver test stub

LineChart/BarChart use `ResizeObserver`, which jsdom doesn't implement. Add a no-op stub to the shared test setup so chart tests can render.

**Files:** modify `ct_ui/src/test/setup.ts`.

- [ ] **Step 1: Append to `ct_ui/src/test/setup.ts`:**
```ts
import { vi } from 'vitest'

// jsdom has no ResizeObserver; chart components instantiate one in an effect.
vi.stubGlobal(
  'ResizeObserver',
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  },
)
```

- [ ] **Step 2: Verify the suite still passes**

Run: `cd ct_ui && npm run test`
Expected: all existing tests still pass (the stub is inert until a chart test uses it).

- [ ] **Step 3: Commit**
```bash
git add ct_ui/src/test/setup.ts
git commit -m "test(ct_ui): stub ResizeObserver for chart tests"
```

---

## Task 3: Sparkline

**Files:** create `ct_ui/src/components/charts/Sparkline.tsx`, `ct_ui/src/components/charts/Sparkline.test.tsx`.

- [ ] **Step 1: Write the failing test** — `ct_ui/src/components/charts/Sparkline.test.tsx`:
```tsx
import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'
import { Sparkline } from './Sparkline'

describe('Sparkline', () => {
  it('renders an area fill path, a line path, and an end dot by default', () => {
    const { container } = render(<Sparkline values={[1, 5, 3, 8, 4]} />)
    expect(container.querySelectorAll('path')).toHaveLength(2) // area + line
    expect(container.querySelector('circle')).toBeInTheDocument()
    expect(container.querySelector('linearGradient')).toBeInTheDocument()
  })
  it('omits the area fill when fill=false', () => {
    const { container } = render(<Sparkline values={[1, 2, 3]} fill={false} />)
    expect(container.querySelectorAll('path')).toHaveLength(1) // line only
  })
  it('honors width/height', () => {
    const { container } = render(<Sparkline values={[1, 2]} w={56} h={20} />)
    const svg = container.querySelector('svg')!
    expect(svg.getAttribute('width')).toBe('56')
    expect(svg.getAttribute('height')).toBe('20')
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/charts/Sparkline.test.tsx`
Expected: FAIL — cannot resolve `./Sparkline`.

- [ ] **Step 3: Implement `ct_ui/src/components/charts/Sparkline.tsx`** (ported; gradient id via `useId`):
```tsx
import { useId } from 'react'

const ACCENT = 'var(--accent)'

export function Sparkline({
  values, w = 96, h = 30, color = ACCENT, fill = true, strokeW = 1.75,
}: {
  values: number[]
  w?: number
  h?: number
  color?: string
  fill?: boolean
  strokeW?: number
}) {
  const max = Math.max(...values)
  const min = Math.min(...values)
  const rng = max - min || 1
  const pts = values.map((v, i) => {
    const x = (i / (values.length - 1)) * w
    const y = h - 3 - ((v - min) / rng) * (h - 6)
    return [x, y] as const
  })
  const d = pts.map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' ')
  const area = d + ` L ${w} ${h} L 0 ${h} Z`
  const gid = 'sg' + useId().replace(/:/g, '')
  return (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} style={{ display: 'block', overflow: 'visible' }}>
      <defs>
        <linearGradient id={gid} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={color} stopOpacity="0.18" />
          <stop offset="1" stopColor={color} stopOpacity="0" />
        </linearGradient>
      </defs>
      {fill && <path d={area} fill={`url(#${gid})`} />}
      <path d={d} fill="none" stroke={color} strokeWidth={strokeW} strokeLinecap="round" strokeLinejoin="round" />
      <circle cx={pts[pts.length - 1][0]} cy={pts[pts.length - 1][1]} r="2.4" fill={color} />
    </svg>
  )
}
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/charts/Sparkline.test.tsx`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**
```bash
git add ct_ui/src/components/charts/Sparkline.tsx ct_ui/src/components/charts/Sparkline.test.tsx
git commit -m "feat(ct_ui): Sparkline chart primitive"
```

---

## Task 4: LineChart

**Files:** create `ct_ui/src/components/charts/LineChart.tsx`, `ct_ui/src/components/charts/LineChart.test.tsx`.

- [ ] **Step 1: Write the failing test** — `ct_ui/src/components/charts/LineChart.test.tsx`:
```tsx
import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'
import { LineChart } from './LineChart'

const SERIES = [
  { name: 'Actual', values: [10, 20, 15, 30], accent: true },
  { name: 'Plan', values: [12, 18, 20, 22], dashed: true },
]

describe('LineChart', () => {
  it('renders a path per series and a legend entry per series', () => {
    const { container, getAllByText } = render(
      <LineChart labels={['Q1', 'Q2', 'Q3', 'Q4']} series={SERIES} />
    )
    // accent series adds an extra area-fill path, so paths >= series count
    expect(container.querySelectorAll('path').length).toBeGreaterThanOrEqual(2)
    expect(getAllByText('Actual').length).toBeGreaterThanOrEqual(1)
    expect(getAllByText('Plan').length).toBeGreaterThanOrEqual(1)
  })
  it('renders y-axis gridline labels via the yfmt formatter', () => {
    const { container } = render(
      <LineChart labels={['Q1', 'Q2']} series={[{ name: 'A', values: [0, 100], accent: true }]} yfmt={(v) => `$${v}`} />
    )
    const texts = Array.from(container.querySelectorAll('text')).map((t) => t.textContent)
    expect(texts.some((t) => t?.startsWith('$'))).toBe(true)
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/charts/LineChart.test.tsx`
Expected: FAIL — cannot resolve `./LineChart`.

- [ ] **Step 3: Implement `ct_ui/src/components/charts/LineChart.tsx`** (ported; gradient id via `useId`, `niceMax` helper inline):
```tsx
import { useEffect, useId, useRef, useState } from 'react'
import type { SeriesItem } from '../../types/card'

const ACCENT = 'var(--accent)'

function niceMax(v: number): number {
  const pow = Math.pow(10, Math.floor(Math.log10(v)))
  const n = v / pow
  const step = n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10
  return step * pow
}

export function LineChart({
  labels, series, yfmt = (v) => String(v), sparse = false, height = 190,
}: {
  labels: (string | number)[]
  series: SeriesItem[]
  yfmt?: (v: number) => string
  sparse?: boolean
  height?: number
}) {
  const wrap = useRef<HTMLDivElement>(null)
  const [w, setW] = useState(520)
  useEffect(() => {
    if (!wrap.current) return
    const ro = new ResizeObserver((es) => setW(es[0].contentRect.width))
    ro.observe(wrap.current)
    return () => ro.disconnect()
  }, [])
  const fillId = 'lc' + useId().replace(/:/g, '')
  const padL = 40, padR = 12, padT = 12, padB = 24
  const h = height
  const allVals = series.flatMap((s) => s.values)
  const max = niceMax(Math.max(...allVals) * 1.08)
  const min = 0
  const n = labels.length
  const x = (i: number) => padL + (i / (n - 1)) * (w - padL - padR)
  const y = (v: number) => padT + (1 - (v - min) / (max - min)) * (h - padT - padB)
  const gridY = [0, 0.25, 0.5, 0.75, 1].map((t) => min + t * (max - min))
  const [hover, setHover] = useState<number | null>(null)

  return (
    <div ref={wrap} style={{ width: '100%', position: 'relative' }}>
      <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} style={{ display: 'block' }}
        onMouseLeave={() => setHover(null)}
        onMouseMove={(e) => {
          const r = e.currentTarget.getBoundingClientRect()
          const mx = e.clientX - r.left
          const i = Math.round(((mx - padL) / (w - padL - padR)) * (n - 1))
          setHover(Math.max(0, Math.min(n - 1, i)))
        }}>
        <defs>
          <linearGradient id={fillId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor={ACCENT} stopOpacity="0.16" />
            <stop offset="1" stopColor={ACCENT} stopOpacity="0" />
          </linearGradient>
        </defs>
        {gridY.map((gv, i) => (
          <g key={i}>
            <line x1={padL} x2={w - padR} y1={y(gv)} y2={y(gv)} stroke="var(--border)" strokeWidth="1" />
            <text x={padL - 8} y={y(gv) + 3} textAnchor="end" fontSize="10" fill="var(--text-faint)" fontFamily="var(--font-mono)">{yfmt(Math.round(gv))}</text>
          </g>
        ))}
        {labels.map((l, i) => (!sparse || i % Math.ceil(n / 8) === 0 || i === n - 1) && (
          <text key={i} x={x(i)} y={h - 7} textAnchor="middle" fontSize="10" fill="var(--text-faint)" fontFamily="var(--font-mono)">{l}</text>
        ))}
        {series.map((s, si) => {
          const d = s.values.map((v, i) => (i ? 'L' : 'M') + x(i).toFixed(1) + ' ' + y(v).toFixed(1)).join(' ')
          const col = s.accent ? ACCENT : 'var(--gray-300)'
          return (
            <g key={si}>
              {s.accent && <path d={d + ` L ${x(n - 1)} ${y(0)} L ${x(0)} ${y(0)} Z`} fill={`url(#${fillId})`} />}
              <path d={d} fill="none" stroke={col} strokeWidth={s.accent ? 2.4 : 1.6}
                strokeDasharray={s.dashed ? '4 4' : 'none'} strokeLinecap="round" strokeLinejoin="round" />
            </g>
          )
        })}
        {hover != null && (
          <g>
            <line x1={x(hover)} x2={x(hover)} y1={padT} y2={h - padB} stroke="var(--accent)" strokeWidth="1" strokeOpacity="0.35" />
            {series.map((s, si) => <circle key={si} cx={x(hover)} cy={y(s.values[hover])} r="3.5" fill="var(--surface)" stroke={s.accent ? ACCENT : 'var(--gray-400)'} strokeWidth="2" />)}
          </g>
        )}
      </svg>
      {hover != null && (
        <div style={{ position: 'absolute', left: Math.min(Math.max(x(hover) - 60, 4), w - 124), top: 4,
          background: 'var(--gray-900)', color: '#fff', padding: '7px 10px', borderRadius: 8,
          fontSize: 11, pointerEvents: 'none', boxShadow: 'var(--shadow-pop)', minWidth: 96 }}>
          <div style={{ opacity: 0.6, marginBottom: 3, fontFamily: 'var(--font-mono)' }}>{labels[hover]}</div>
          {series.map((s, si) => (
            <div key={si} style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
              <span style={{ opacity: 0.8 }}>{s.name}</span>
              <span className="mono" style={{ fontWeight: 600 }}>{yfmt(s.values[hover])}</span>
            </div>
          ))}
        </div>
      )}
      <div style={{ display: 'flex', gap: 14, marginTop: 6, paddingLeft: 40 }}>
        {series.map((s, si) => (
          <div key={si} style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 11, color: 'var(--text-soft)' }}>
            <span style={{ width: 14, height: 0, borderTop: `2px ${s.dashed ? 'dashed' : 'solid'} ${s.accent ? 'var(--accent)' : 'var(--gray-300)'}` }} />
            {s.name}
          </div>
        ))}
      </div>
    </div>
  )
}
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/charts/LineChart.test.tsx`
Expected: PASS (2 tests).

- [ ] **Step 5: Commit**
```bash
git add ct_ui/src/components/charts/LineChart.tsx ct_ui/src/components/charts/LineChart.test.tsx
git commit -m "feat(ct_ui): LineChart chart primitive"
```

---

## Task 5: BarChart

**Files:** create `ct_ui/src/components/charts/BarChart.tsx`, `ct_ui/src/components/charts/BarChart.test.tsx`.

- [ ] **Step 1: Write the failing test** — `ct_ui/src/components/charts/BarChart.test.tsx`:
```tsx
import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'
import { BarChart } from './BarChart'

describe('BarChart', () => {
  it('renders a value bar per data point and its label', () => {
    const { getByText, container } = render(
      <BarChart labels={['West', 'East', 'South']} values={[428, 386, 512]} />
    )
    // each bar has a transparent hit-rect + a visible value-rect = 2 rects/bar
    expect(container.querySelectorAll('rect').length).toBe(6)
    expect(getByText('West')).toBeInTheDocument()
    expect(getByText('East')).toBeInTheDocument()
    expect(getByText('South')).toBeInTheDocument()
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/charts/BarChart.test.tsx`
Expected: FAIL — cannot resolve `./BarChart`.

- [ ] **Step 3: Implement `ct_ui/src/components/charts/BarChart.tsx`** (ported):
```tsx
import { useEffect, useRef, useState } from 'react'

function niceMax(v: number): number {
  const pow = Math.pow(10, Math.floor(Math.log10(v)))
  const n = v / pow
  const step = n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10
  return step * pow
}

export function BarChart({
  labels, values, yfmt = (v) => String(v), height = 190,
}: {
  labels: string[]
  values: number[]
  yfmt?: (v: number) => string
  height?: number
}) {
  const wrap = useRef<HTMLDivElement>(null)
  const [w, setW] = useState(520)
  useEffect(() => {
    if (!wrap.current) return
    const ro = new ResizeObserver((es) => setW(es[0].contentRect.width))
    ro.observe(wrap.current)
    return () => ro.disconnect()
  }, [])
  const padL = 40, padR = 8, padT = 12, padB = 24, h = height
  const max = niceMax(Math.max(...values) * 1.1)
  const n = values.length
  const bw = (w - padL - padR) / n
  const barW = Math.min(bw * 0.56, 54)
  const y = (v: number) => padT + (1 - v / max) * (h - padT - padB)
  const gridY = [0, 0.5, 1].map((t) => t * max)
  const [hover, setHover] = useState<number | null>(null)
  return (
    <div ref={wrap} style={{ width: '100%' }}>
      <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} style={{ display: 'block' }}>
        {gridY.map((gv, i) => (
          <g key={i}>
            <line x1={padL} x2={w - padR} y1={y(gv)} y2={y(gv)} stroke="var(--border)" strokeWidth="1" />
            <text x={padL - 8} y={y(gv) + 3} textAnchor="end" fontSize="10" fill="var(--text-faint)" fontFamily="var(--font-mono)">{yfmt(Math.round(gv))}</text>
          </g>
        ))}
        {values.map((v, i) => {
          const cx = padL + bw * i + bw / 2
          const top = y(v)
          const on = hover === i
          return (
            <g key={i} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)} style={{ cursor: 'default' }}>
              <rect x={cx - barW / 2} y={padT} width={barW} height={h - padT - padB} fill="transparent" />
              <rect x={cx - barW / 2} y={top} width={barW} height={Math.max(0, h - padB - top)} rx="3"
                fill={on ? 'var(--accent-strong)' : 'var(--accent)'} opacity={on ? 1 : 0.9} style={{ transition: 'fill .12s' }} />
              {on && <text x={cx} y={top - 6} textAnchor="middle" fontSize="11" fontWeight="600" fill="var(--text)" fontFamily="var(--font-mono)">{yfmt(v)}</text>}
              <text x={cx} y={h - 7} textAnchor="middle" fontSize="10" fill="var(--text-soft)">{labels[i]}</text>
            </g>
          )
        })}
      </svg>
    </div>
  )
}
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/charts/BarChart.test.tsx`
Expected: PASS (1 test).

- [ ] **Step 5: Commit**
```bash
git add ct_ui/src/components/charts/BarChart.tsx ct_ui/src/components/charts/BarChart.test.tsx
git commit -m "feat(ct_ui): BarChart chart primitive"
```

---

## Task 6: Donut

**Files:** create `ct_ui/src/components/charts/Donut.tsx`, `ct_ui/src/components/charts/Donut.test.tsx`.

- [ ] **Step 1: Write the failing test** — `ct_ui/src/components/charts/Donut.test.tsx`:
```tsx
import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { Donut } from './Donut'

const SEGMENTS = [
  { name: 'Regional', value: 42 },
  { name: 'National', value: 31 },
  { name: 'Parcel', value: 27 },
]

describe('Donut', () => {
  it('renders an arc path per segment and the total in the center', () => {
    const { container } = render(<Donut segments={SEGMENTS} />)
    expect(container.querySelectorAll('path')).toHaveLength(3)
    expect(screen.getByText('100%')).toBeInTheDocument()
  })
  it('renders a legend row per segment with its name and percent', () => {
    render(<Donut segments={SEGMENTS} />)
    expect(screen.getByText('Regional')).toBeInTheDocument()
    expect(screen.getByText('42%')).toBeInTheDocument()
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/charts/Donut.test.tsx`
Expected: FAIL — cannot resolve `./Donut`.

- [ ] **Step 3: Implement `ct_ui/src/components/charts/Donut.tsx`** (ported):
```tsx
import type { DonutSegment } from '../../types/card'

export function Donut({ segments, size = 132 }: { segments: DonutSegment[]; size?: number }) {
  const total = segments.reduce((a, s) => a + s.value, 0)
  const R = size / 2, r = R - 13, cx = R, cy = R
  const cols = ['var(--accent)', 'oklch(0.66 0.12 235)', 'oklch(0.74 0.10 215)', 'var(--gray-300)', 'oklch(0.70 0.11 255)']
  let a0 = -Math.PI / 2
  const arcs = segments.map((s, i) => {
    const frac = s.value / total
    const a1 = a0 + frac * Math.PI * 2
    const large = frac > 0.5 ? 1 : 0
    const p = (ang: number, rad: number) => [cx + Math.cos(ang) * rad, cy + Math.sin(ang) * rad] as const
    const [x0, y0] = p(a0, R - 1), [x1, y1] = p(a1, R - 1)
    const [xi1, yi1] = p(a1, r), [xi0, yi0] = p(a0, r)
    const d = `M ${x0} ${y0} A ${R - 1} ${R - 1} 0 ${large} 1 ${x1} ${y1} L ${xi1} ${yi1} A ${r} ${r} 0 ${large} 0 ${xi0} ${yi0} Z`
    a0 = a1
    return { d, col: cols[i % cols.length], s }
  })
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 16, flexWrap: 'wrap' }}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} style={{ flex: 'none' }}>
        {arcs.map((a, i) => <path key={i} d={a.d} fill={a.col} stroke="var(--surface)" strokeWidth="1.5" />)}
        <text x={cx} y={cy - 2} textAnchor="middle" fontSize="20" fontWeight="700" fill="var(--text)" fontFamily="var(--font-ui)">{total}%</text>
        <text x={cx} y={cy + 15} textAnchor="middle" fontSize="9.5" fill="var(--text-faint)" fontFamily="var(--font-mono)">TOTAL</text>
      </svg>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 7, minWidth: 120 }}>
        {arcs.map((a, i) => (
          <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12.5 }}>
            <span style={{ width: 9, height: 9, borderRadius: 3, background: a.col, flex: 'none' }} />
            <span style={{ color: 'var(--text-soft)', flex: 1 }}>{a.s.name}</span>
            <span className="mono" style={{ fontWeight: 600 }}>{a.s.value}%</span>
          </div>
        ))}
      </div>
    </div>
  )
}
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/charts/Donut.test.tsx`
Expected: PASS (2 tests).

- [ ] **Step 5: Commit**
```bash
git add ct_ui/src/components/charts/Donut.tsx ct_ui/src/components/charts/Donut.test.tsx
git commit -m "feat(ct_ui): Donut chart primitive"
```

---

## Task 7: KpiCard

**Files:** create `ct_ui/src/components/cards/KpiCard.tsx`, `ct_ui/src/components/cards/KpiCard.test.tsx`.

- [ ] **Step 1: Write the failing test** — `ct_ui/src/components/cards/KpiCard.test.tsx`:
```tsx
import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { KpiCard } from './KpiCard'
import type { KpiData } from '../../types/card'

const OTD: KpiData = {
  value: '94.2', unit: '%', delta: 1.8, deltaLabel: 'vs last wk',
  spark: [90, 91, 92, 94], good: 'up', foot: '12,840 shipments',
}

describe('KpiCard', () => {
  it('renders value, unit, foot, and delta label', () => {
    render(<KpiCard data={OTD} />)
    expect(screen.getByText('94.2')).toBeInTheDocument()
    expect(screen.getByText('%')).toBeInTheDocument()
    expect(screen.getByText('12,840 shipments')).toBeInTheDocument()
    expect(screen.getByText('vs last wk')).toBeInTheDocument()
  })
  it('shows a positive (pos-toned) delta pill when delta direction matches good', () => {
    const { container } = render(<KpiCard data={OTD} />)
    expect(container.querySelector('.pill-pos')).toBeInTheDocument()
    expect(screen.getByText(/1\.8pp/)).toBeInTheDocument()
  })
  it('shows a negative pill when a "down-is-good" metric goes up', () => {
    const back: KpiData = { ...OTD, value: '312', unit: '', delta: 14, good: 'down', foot: '$1.2M value' }
    const { container } = render(<KpiCard data={back} />)
    expect(container.querySelector('.pill-neg')).toBeInTheDocument()
    expect(screen.getByText('14')).toBeInTheDocument() // integer count, no 'pp'
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/cards/KpiCard.test.tsx`
Expected: FAIL — cannot resolve `./KpiCard`.

- [ ] **Step 3: Implement `ct_ui/src/components/cards/KpiCard.tsx`** (uses the Plan 2 `Pill` + `Icon` and the `Sparkline`):
```tsx
import { Sparkline } from '../charts/Sparkline'
import { Pill } from '../ui/Pill'
import { Icon } from '../ui/Icon'
import { kpiDeltaSuffix } from '../../lib/format'
import type { KpiData } from '../../types/card'

export function KpiCard({ data }: { data: KpiData }) {
  const up = data.delta >= 0
  const isGood = (data.good === 'up' && up) || (data.good === 'down' && !up)
  const tone = isGood ? 'pos' : 'neg'
  const color = isGood ? 'var(--pos)' : 'var(--neg)'
  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%', justifyContent: 'space-between', gap: 12 }}>
      <div style={{ display: 'flex', alignItems: 'flex-end', gap: 10 }}>
        <div className="tnum" style={{ fontSize: 34, fontWeight: 700, letterSpacing: '-0.02em', lineHeight: 1 }}>
          {data.value}
          <span style={{ fontSize: 18, fontWeight: 600, color: 'var(--text-soft)', marginLeft: 2 }}>{data.unit}</span>
        </div>
        <span style={{ marginBottom: 3 }}>
          <Pill tone={tone}>
            <Icon name={up ? 'arrowUp' : 'arrowDown'} size={12} stroke={2.4} />
            <span className="tnum">{Math.abs(data.delta)}{kpiDeltaSuffix(data.value, data.unit)}</span>
          </Pill>
        </span>
      </div>
      <div style={{ marginLeft: -2 }}>
        <Sparkline values={data.spark} w={220} h={40} color={color} />
      </div>
      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, color: 'var(--text-faint)' }}>
        <span>{data.foot}</span>
        <span className="mono">{data.deltaLabel}</span>
      </div>
    </div>
  )
}
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/cards/KpiCard.test.tsx`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**
```bash
git add ct_ui/src/components/cards/KpiCard.tsx ct_ui/src/components/cards/KpiCard.test.tsx
git commit -m "feat(ct_ui): KpiCard renderer"
```

---

## Task 8: TableCard

**Files:** create `ct_ui/src/components/cards/TableCard.tsx`, `ct_ui/src/components/cards/TableCard.test.tsx`.

Status pills reuse the Plan 2 `Pill`: kind `ok→pos`, `low→warn`, `out→neg`, with a leading dot (a `currentColor` child span). Spark cells reuse `Sparkline` (no fill, gray).

- [ ] **Step 1: Write the failing test** — `ct_ui/src/components/cards/TableCard.test.tsx`:
```tsx
import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { TableCard } from './TableCard'
import type { TableData } from '../../types/card'

const DATA: TableData = {
  cols: [
    { k: 'sku', label: 'SKU', mono: true },
    { k: 'name', label: 'Product' },
    { k: 'trend', label: '7d', align: 'right', type: 'spark' },
    { k: 'status', label: 'Stock', type: 'pill' },
  ],
  rows: [
    { sku: 'SKU-4821', name: 'Cordless Drill', trend: [1, 3, 2, 5], status: ['ok', 'In stock'] },
    { sku: 'SKU-9402', name: 'Tarp', trend: [5, 2, 1], status: ['out', 'Backorder'] },
  ],
}

describe('TableCard', () => {
  it('renders column headers and row cells', () => {
    render(<TableCard data={DATA} />)
    expect(screen.getByText('SKU')).toBeInTheDocument()
    expect(screen.getByText('SKU-4821')).toBeInTheDocument()
    expect(screen.getByText('Cordless Drill')).toBeInTheDocument()
  })
  it('renders pill cells with the right tone and spark cells as svg', () => {
    const { container } = render(<TableCard data={DATA} />)
    expect(screen.getByText('In stock').closest('.pill-pos')).toBeInTheDocument()
    expect(screen.getByText('Backorder').closest('.pill-neg')).toBeInTheDocument()
    // one sparkline svg per row (spark column)
    expect(container.querySelectorAll('svg').length).toBe(2)
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/cards/TableCard.test.tsx`
Expected: FAIL — cannot resolve `./TableCard`.

- [ ] **Step 3: Implement `ct_ui/src/components/cards/TableCard.tsx`:**
```tsx
import { Sparkline } from '../charts/Sparkline'
import { Pill, type PillTone } from '../ui/Pill'
import type { TableData, TableCol } from '../../types/card'

const PILL_TONE: Record<string, PillTone> = { ok: 'pos', low: 'warn', out: 'neg' }

function StatusPill({ kind, label }: { kind: string; label: string }) {
  return (
    <Pill tone={PILL_TONE[kind] ?? 'neutral'}>
      <span style={{ width: 6, height: 6, borderRadius: 999, background: 'currentColor', display: 'inline-block' }} />
      {label}
    </Pill>
  )
}

function cell(col: TableCol, row: Record<string, unknown>) {
  if (col.type === 'pill') {
    const [kind, label] = row[col.k] as [string, string]
    return <StatusPill kind={kind} label={label} />
  }
  if (col.type === 'spark') {
    return (
      <span style={{ display: 'inline-block', verticalAlign: 'middle' }}>
        <Sparkline values={row[col.k] as number[]} w={56} h={20} fill={false} strokeW={1.5} color="var(--gray-400)" />
      </span>
    )
  }
  return <>{row[col.k] as string}</>
}

export function TableCard({ data }: { data: TableData }) {
  const nameKey = data.cols[1]?.k
  return (
    <div className="scroll" style={{ overflowX: 'auto', margin: '0 -4px' }}>
      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
        <thead>
          <tr>
            {data.cols.map((c) => (
              <th key={c.k} className="eyebrow" style={{
                textAlign: c.align || 'left', padding: '0 10px 9px', fontSize: 10.5,
                color: 'var(--text-faint)', fontWeight: 'var(--label-weight)', whiteSpace: 'nowrap',
                borderBottom: '1px solid var(--border)',
              }}>{c.label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.rows.map((row, ri) => (
            <tr key={ri} className="tr-hover"
              style={{ borderBottom: ri < data.rows.length - 1 ? '1px solid var(--gray-100)' : 'none' }}>
              {data.cols.map((c) => (
                <td key={c.k} style={{
                  textAlign: c.align || 'left', padding: '9px 10px', whiteSpace: 'nowrap',
                  fontFamily: c.mono ? 'var(--font-mono)' : 'inherit',
                  color: c.mono ? 'var(--text-soft)' : 'var(--text)',
                  fontWeight: c.k === nameKey ? 500 : 400,
                }}>{cell(c, row)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/cards/TableCard.test.tsx`
Expected: PASS (2 tests).

- [ ] **Step 5: Commit**
```bash
git add ct_ui/src/components/cards/TableCard.tsx ct_ui/src/components/cards/TableCard.test.tsx
git commit -m "feat(ct_ui): TableCard renderer"
```

---

## Task 9: FormCard

**Files:** create `ct_ui/src/components/cards/FormCard.tsx`, `ct_ui/src/components/cards/FormCard.test.tsx`.

Validates required fields → warn toast if missing; on success shows the success panel + "Add another" and an ok toast. Uses the global toast store (no API write yet).

- [ ] **Step 1: Write the failing test** — `ct_ui/src/components/cards/FormCard.test.tsx`:
```tsx
import { describe, it, expect, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { FormCard } from './FormCard'
import { useToastStore } from '../../store/toast'
import type { FormData } from '../../types/card'

const FORM: FormData = {
  submitLabel: 'Submit request',
  fields: [
    { k: 'asset', label: 'Asset', type: 'select', options: ['Forklift #4', 'Conveyor B'], req: true },
    { k: 'issue', label: 'Issue', type: 'text', placeholder: 'Describe', req: true },
    { k: 'priority', label: 'Priority', type: 'segment', options: ['Low', 'High'] },
    { k: 'notes', label: 'Notes', type: 'textarea' },
  ],
}

beforeEach(() => useToastStore.setState({ toasts: [] }))

describe('FormCard', () => {
  it('renders a labelled control per field and marks required ones', () => {
    render(<FormCard data={FORM} />)
    expect(screen.getByText('Asset')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Submit request' })).toBeInTheDocument()
    expect(screen.getAllByText('*').length).toBe(2) // two required fields
  })
  it('warns and does not submit when required fields are missing', async () => {
    render(<FormCard data={FORM} />)
    await userEvent.click(screen.getByRole('button', { name: 'Submit request' }))
    expect(useToastStore.getState().toasts.at(-1)?.kind).toBe('warn')
    expect(screen.queryByText('Saved successfully')).not.toBeInTheDocument()
  })
  it('shows the success panel after a valid submit', async () => {
    render(<FormCard data={FORM} />)
    await userEvent.selectOptions(screen.getByRole('combobox'), 'Forklift #4')
    await userEvent.type(screen.getByPlaceholderText('Describe'), 'Broken wheel')
    await userEvent.click(screen.getByRole('button', { name: 'Submit request' }))
    expect(screen.getByText('Saved successfully')).toBeInTheDocument()
    expect(useToastStore.getState().toasts.at(-1)?.kind).toBe('ok')
    expect(screen.getByRole('button', { name: 'Add another' })).toBeInTheDocument()
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/cards/FormCard.test.tsx`
Expected: FAIL — cannot resolve `./FormCard`.

- [ ] **Step 3: Implement `ct_ui/src/components/cards/FormCard.tsx`:**
```tsx
import { useState, type CSSProperties } from 'react'
import { Icon } from '../ui/Icon'
import { useToastStore } from '../../store/toast'
import type { FormData } from '../../types/card'

const inputStyle: CSSProperties = {
  width: '100%', border: '1px solid var(--border-strong)', borderRadius: 'var(--radius-sm)',
  padding: '8px 10px', fontSize: 13, fontFamily: 'inherit', color: 'var(--text)',
  background: 'var(--surface)', outline: 'none',
}

export function FormCard({ data }: { data: FormData }) {
  const push = useToastStore((s) => s.push)
  const [vals, setVals] = useState<Record<string, string>>({})
  const [done, setDone] = useState(false)
  const set = (k: string, v: string) => setVals((s) => ({ ...s, [k]: v }))

  const submit = () => {
    const missing = data.fields.filter((f) => f.req && !vals[f.k])
    if (missing.length) { push('Fill required fields', 'warn'); return }
    setDone(true)
    push('Saved successfully', 'ok')
  }

  if (done) {
    return (
      <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: 12, padding: '20px 0', textAlign: 'center', minHeight: 160 }}>
        <div style={{ width: 46, height: 46, borderRadius: 999, background: 'var(--pos-soft)', color: 'var(--pos)', display: 'grid', placeItems: 'center' }}>
          <Icon name="check" size={24} stroke={2.4} />
        </div>
        <div style={{ fontWeight: 600 }}>Saved successfully</div>
        <div style={{ fontSize: 12.5, color: 'var(--text-soft)', maxWidth: 240 }}>The record was written to the operational system and will sync to connected views.</div>
        <button onClick={() => { setDone(false); setVals({}) }} className="btn-ghost" style={{ marginTop: 4 }}>Add another</button>
      </div>
    )
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 11 }}>
      {data.fields.map((f) => (
        <div key={f.k} style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
          <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-soft)', display: 'flex', gap: 4 }}>
            {f.label}{f.req && <span style={{ color: 'var(--neg)' }}>*</span>}
          </label>
          {f.type === 'textarea' ? (
            <textarea rows={2} placeholder={f.placeholder} value={vals[f.k] || ''} onChange={(e) => set(f.k, e.target.value)} style={{ ...inputStyle, resize: 'vertical' }} />
          ) : f.type === 'select' ? (
            <select value={vals[f.k] || ''} onChange={(e) => set(f.k, e.target.value)} style={{ ...inputStyle, appearance: 'none', cursor: 'pointer' }}>
              <option value="" disabled>Select…</option>
              {f.options?.map((o) => <option key={o} value={o}>{o}</option>)}
            </select>
          ) : f.type === 'segment' ? (
            <div style={{ display: 'flex', gap: 5, flexWrap: 'wrap' }}>
              {f.options?.map((o) => (
                <button key={o} type="button" onClick={() => set(f.k, o)} style={{
                  padding: '6px 11px', borderRadius: 'var(--radius-sm)', fontSize: 12.5, fontWeight: 500,
                  border: '1px solid ' + (vals[f.k] === o ? 'var(--accent)' : 'var(--border-strong)'),
                  background: vals[f.k] === o ? 'var(--accent-soft)' : 'var(--surface)',
                  color: vals[f.k] === o ? 'var(--accent-strong)' : 'var(--text-soft)',
                }}>{o}</button>
              ))}
            </div>
          ) : (
            <input type={f.type === 'number' ? 'number' : f.type === 'date' ? 'date' : 'text'} placeholder={f.placeholder}
              value={vals[f.k] || ''} onChange={(e) => set(f.k, e.target.value)} style={inputStyle} />
          )}
        </div>
      ))}
      <button type="button" onClick={submit} className="btn-primary" style={{ marginTop: 4, width: '100%', justifyContent: 'center' }}>
        {data.submitLabel}
      </button>
    </div>
  )
}
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/cards/FormCard.test.tsx`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**
```bash
git add ct_ui/src/components/cards/FormCard.tsx ct_ui/src/components/cards/FormCard.test.tsx
git commit -m "feat(ct_ui): FormCard renderer"
```

---

## Task 10: CardBody (type switch)

**Files:** create `ct_ui/src/components/cards/LineCard.tsx`, `BarCard.tsx`, `DonutCard.tsx`, `CardBody.tsx`, `ct_ui/src/components/cards/CardBody.test.tsx`.

`LineCard`/`BarCard` wrap the charts and resolve the `yfmt` token to a formatter. `DonutCard` wraps `Donut`. `CardBody` switches on `card.type`.

- [ ] **Step 1: Write the failing test** — `ct_ui/src/components/cards/CardBody.test.tsx`:
```tsx
import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { CardBody } from './CardBody'
import type { Card } from '../../types/card'

function card(type: Card['type'], data: Card['data']): Card {
  return { id: 'c1', key: 'k', type, title: 'T', span: type === 'kpi' || type === 'donut' ? 1 : 2, position: 0, data }
}

describe('CardBody', () => {
  it('routes kpi → value', () => {
    render(<CardBody card={card('kpi', { value: '94.2', unit: '%', delta: 1, deltaLabel: 'x', spark: [1, 2], good: 'up', foot: 'f' })} />)
    expect(screen.getByText('94.2')).toBeInTheDocument()
  })
  it('routes donut → total', () => {
    render(<CardBody card={card('donut', { segments: [{ name: 'A', value: 60 }, { name: 'B', value: 40 }] })} />)
    expect(screen.getByText('100%')).toBeInTheDocument()
  })
  it('routes table → cell', () => {
    render(<CardBody card={card('table', { cols: [{ k: 'a', label: 'A' }], rows: [{ a: 'hello' }] })} />)
    expect(screen.getByText('hello')).toBeInTheDocument()
  })
  it('routes form → submit button', () => {
    render(<CardBody card={card('form', { submitLabel: 'Go', fields: [] })} />)
    expect(screen.getByRole('button', { name: 'Go' })).toBeInTheDocument()
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/cards/CardBody.test.tsx`
Expected: FAIL — cannot resolve `./CardBody`.

- [ ] **Step 3: Implement the wrappers + switch.**

`ct_ui/src/components/cards/LineCard.tsx`:
```tsx
import { LineChart } from '../charts/LineChart'
import { formatterFor } from '../../lib/format'
import type { LineData } from '../../types/card'

export function LineCard({ data }: { data: LineData }) {
  return <LineChart labels={data.labels} series={data.series} yfmt={formatterFor(data.yfmt)} sparse={data.sparse} />
}
```

`ct_ui/src/components/cards/BarCard.tsx`:
```tsx
import { BarChart } from '../charts/BarChart'
import { formatterFor } from '../../lib/format'
import type { BarData } from '../../types/card'

export function BarCard({ data }: { data: BarData }) {
  return <BarChart labels={data.labels} values={data.values} yfmt={formatterFor(data.yfmt)} />
}
```

`ct_ui/src/components/cards/DonutCard.tsx`:
```tsx
import { Donut } from '../charts/Donut'
import type { DonutData } from '../../types/card'

export function DonutCard({ data }: { data: DonutData }) {
  return <Donut segments={data.segments} />
}
```

`ct_ui/src/components/cards/CardBody.tsx`:
```tsx
import { KpiCard } from './KpiCard'
import { LineCard } from './LineCard'
import { BarCard } from './BarCard'
import { DonutCard } from './DonutCard'
import { TableCard } from './TableCard'
import { FormCard } from './FormCard'
import type { Card, KpiData, LineData, BarData, DonutData, TableData, FormData } from '../../types/card'

export function CardBody({ card }: { card: Card }) {
  switch (card.type) {
    case 'kpi': return <KpiCard data={card.data as KpiData} />
    case 'line': return <LineCard data={card.data as LineData} />
    case 'bar': return <BarCard data={card.data as BarData} />
    case 'donut': return <DonutCard data={card.data as DonutData} />
    case 'table': return <TableCard data={card.data as TableData} />
    case 'form': return <FormCard data={card.data as FormData} />
    default: return null
  }
}
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/cards/CardBody.test.tsx`
Expected: PASS (4 tests).

- [ ] **Step 5: Commit**
```bash
git add ct_ui/src/components/cards/LineCard.tsx ct_ui/src/components/cards/BarCard.tsx ct_ui/src/components/cards/DonutCard.tsx ct_ui/src/components/cards/CardBody.tsx ct_ui/src/components/cards/CardBody.test.tsx
git commit -m "feat(ct_ui): card wrappers + CardBody type switch"
```

---

## Task 11: CardShell + card styles + gallery

**Files:** create `ct_ui/src/components/cards/CardShell.tsx`, `ct_ui/src/components/cards/cards.css`, `ct_ui/src/components/cards/CardShell.test.tsx`; modify `ct_ui/src/index.css` and `ct_ui/src/App.tsx`.

- [ ] **Step 1: Create `ct_ui/src/components/cards/cards.css`** (ported from the prototype's components.css):
```css
/* ---------- card shell ---------- */
.opcard { min-width: 0; }
.opcard-inner {
  background: var(--surface); border: var(--card-border-w) solid var(--border); border-radius: var(--radius);
  padding: var(--card-pad); height: 100%; display: flex; flex-direction: column;
  box-shadow: var(--shadow-card);
  transition: box-shadow .16s, border-color .16s; position: relative;
}
.opcard-inner:hover { box-shadow: var(--shadow-pop); }
/* dragging beats hover so the lifted shadow shows while a card is grabbed */
.opcard-inner.is-dragging { box-shadow: var(--shadow-drag) !important; }
.opcard[data-span="1"] .opcard-inner { min-height: 168px; }
.opcard-head { display: flex; align-items: center; gap: 9px; margin-bottom: 14px; }
.opcard-body { flex: 1; min-height: 0; display: flex; flex-direction: column; justify-content: center; }
.opcard[data-span="1"] .opcard-body { justify-content: flex-end; }
.drag-handle {
  width: 20px; height: 24px; margin-left: -4px; border: none; background: transparent; color: var(--text-faint);
  cursor: grab; opacity: 0; transition: opacity .14s; display: grid; place-items: center; flex: none;
}
.opcard-inner:hover .drag-handle { opacity: 1; }
.drag-handle:active { cursor: grabbing; }
.card-type-chip {
  width: 24px; height: 24px; border-radius: 7px; background: var(--accent-softer); color: var(--accent);
  display: grid; place-items: center; flex: none;
}
.ai-chip {
  display: inline-flex; align-items: center; gap: 3px; font-size: 9.5px; font-weight: 700; letter-spacing: .03em;
  padding: 1px 6px 1px 5px; border-radius: 999px; background: var(--accent-soft); color: var(--accent-strong); flex: none;
}
.tr-hover:hover td { background: var(--surface-2); }
```

- [ ] **Step 2: Add the import to `ct_ui/src/index.css`** (after the ui.css import):
```css
@import './components/cards/cards.css';
```

- [ ] **Step 3: Write the failing test** — `ct_ui/src/components/cards/CardShell.test.tsx`:
```tsx
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { CardShell } from './CardShell'
import { useToastStore } from '../../store/toast'
import type { Card } from '../../types/card'

const CARD: Card = {
  id: 'kpi-1', key: 'otd', type: 'kpi', title: 'On-time delivery', subtitle: 'last 14d', span: 1, position: 0,
  data: { value: '94.2', unit: '%', delta: 1.8, deltaLabel: 'vs last wk', spark: [1, 2, 3], good: 'up', foot: '12,840 shipments' },
}

beforeEach(() => useToastStore.setState({ toasts: [] }))

function noop() {}

describe('CardShell', () => {
  it('renders the title, subtitle, type-icon chip, drag handle, and body', () => {
    const { container } = render(<CardShell card={CARD} onExpand={noop} onDuplicate={noop} onRemove={noop} />)
    expect(screen.getByRole('heading', { name: 'On-time delivery' })).toBeInTheDocument()
    expect(screen.getByText('last 14d')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Drag to reorder' })).toBeInTheDocument()
    expect(container.querySelector('.card-type-chip')).toBeInTheDocument()
    expect(screen.getByText('94.2')).toBeInTheDocument() // CardBody rendered
  })
  it('opens the ⋯ menu and fires action callbacks', async () => {
    const onExpand = vi.fn(), onDuplicate = vi.fn(), onRemove = vi.fn()
    render(<CardShell card={CARD} onExpand={onExpand} onDuplicate={onDuplicate} onRemove={onRemove} />)
    await userEvent.click(screen.getByRole('button', { name: 'Card options' }))
    await userEvent.click(screen.getByRole('button', { name: /Open fullscreen/ }))
    expect(onExpand).toHaveBeenCalledOnce()
    await userEvent.click(screen.getByRole('button', { name: 'Card options' }))
    await userEvent.click(screen.getByRole('button', { name: /Remove/ }))
    expect(onRemove).toHaveBeenCalledOnce()
  })
  it('default Refresh action toasts', async () => {
    render(<CardShell card={CARD} onExpand={noop} onDuplicate={noop} onRemove={noop} />)
    await userEvent.click(screen.getByRole('button', { name: 'Card options' }))
    await userEvent.click(screen.getByRole('button', { name: /Refresh data/ }))
    expect(useToastStore.getState().toasts.at(-1)?.msg).toMatch(/Refreshed/)
  })
  it('shows the AI badge only when aiBadge is set', () => {
    const { rerender } = render(<CardShell card={CARD} onExpand={noop} onDuplicate={noop} onRemove={noop} />)
    expect(screen.queryByText('AI')).not.toBeInTheDocument()
    rerender(<CardShell card={CARD} aiBadge onExpand={noop} onDuplicate={noop} onRemove={noop} />)
    expect(screen.getByText('AI')).toBeInTheDocument()
  })
})
```

- [ ] **Step 4: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/cards/CardShell.test.tsx`
Expected: FAIL — cannot resolve `./CardShell`.

- [ ] **Step 5: Implement `ct_ui/src/components/cards/CardShell.tsx`** (reuses `Popover` + `Icon`; dnd-agnostic via `dragHandleProps`):
```tsx
import { useCallback, useRef, useState, type HTMLAttributes } from 'react'
import { Icon, type IconName } from '../ui/Icon'
import { IconButton } from '../ui/IconButton'
import { Popover } from '../ui/Popover'
import { CardBody } from './CardBody'
import { useToastStore } from '../../store/toast'
import type { Card } from '../../types/card'

const TYPE_ICON: Record<Card['type'], IconName> = {
  kpi: 'kpi', line: 'line', bar: 'bar', donut: 'donut', table: 'table', form: 'form',
}

export function CardShell({
  card, aiBadge = false, isDragging = false, isDragOver = false, dragHandleProps,
  onExpand, onDuplicate, onRemove, onRefresh,
}: {
  card: Card
  aiBadge?: boolean
  isDragging?: boolean
  isDragOver?: boolean
  dragHandleProps?: HTMLAttributes<HTMLButtonElement>
  onExpand: () => void
  onDuplicate: () => void
  onRemove: () => void
  onRefresh?: () => void
}) {
  const [menu, setMenu] = useState(false)
  const menuAnchor = useRef<HTMLDivElement>(null)
  const push = useToastStore((s) => s.push)
  // stable so Popover's effect doesn't re-subscribe on every render of a big board
  const closeMenu = useCallback(() => setMenu(false), [])

  const refresh = () => { if (onRefresh) onRefresh(); else push('Refreshed just now', 'ok') }

  return (
    <div className="opcard" data-span={card.span} style={{
      gridColumn: `span ${card.span}`,
      opacity: isDragging ? 0.35 : 1,
      animation: card._new ? 'card-land .45s cubic-bezier(.2,.8,.2,1)' : 'none',
    }}>
      <div className={'opcard-inner' + (isDragging ? ' is-dragging' : '')} style={{
        outline: isDragOver ? '2px solid var(--accent)' : 'none',
        outlineOffset: 2,
        borderColor: aiBadge ? 'var(--accent-ring)' : 'var(--border)',
      }}>
        <div className="opcard-head">
          <button type="button" className="drag-handle" aria-label="Drag to reorder" title="Drag to reorder" {...dragHandleProps}>
            <Icon name="drag" size={15} />
          </button>
          <div className="card-type-chip"><Icon name={TYPE_ICON[card.type]} size={14} stroke={1.9} /></div>
          <div style={{ minWidth: 0, flex: 1 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
              <h3 style={{ margin: 0, fontSize: 14, fontWeight: 600, letterSpacing: '-0.01em', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{card.title}</h3>
              {aiBadge && <span className="ai-chip"><Icon name="sparkles" size={10} stroke={2} />AI</span>}
            </div>
            {card.subtitle && <div style={{ fontSize: 11.5, color: 'var(--text-faint)', marginTop: 1, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{card.subtitle}</div>}
          </div>
          <div ref={menuAnchor} style={{ position: 'relative', flex: 'none' }}>
            <IconButton name="more" label="Card options" size={16} onClick={() => setMenu((m) => !m)} />
            {menu && (
              <Popover onClose={closeMenu} triggerRef={menuAnchor} className="menu-pop">
                <button type="button" onClick={() => { setMenu(false); onExpand() }}><Icon name="expand" size={15} />Open fullscreen</button>
                <button type="button" onClick={() => { setMenu(false); onDuplicate() }}><Icon name="duplicate" size={15} />Duplicate</button>
                <button type="button" onClick={() => { setMenu(false); refresh() }}><Icon name="refresh" size={15} />Refresh data</button>
                <div style={{ height: 1, background: 'var(--border)', margin: '4px 0' }} />
                <button type="button" className="danger" onClick={() => { setMenu(false); onRemove() }}><Icon name="trash" size={15} />Remove</button>
              </Popover>
            )}
          </div>
        </div>
        <div className="opcard-body"><CardBody card={card} /></div>
      </div>
    </div>
  )
}
```

- [ ] **Step 6: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/cards/CardShell.test.tsx`
Expected: PASS (4 tests).

- [ ] **Step 7: Add a "cards" section to the gallery `ct_ui/src/App.tsx`.**

Add these imports near the other imports:
```tsx
import { CardShell } from './components/cards/CardShell'
import type { Card } from './types/card'
```

Add this seed array above the `App` component (module scope):
```tsx
const DEMO_CARDS: Card[] = [
  { id: 'k1', key: 'otd', type: 'kpi', title: 'On-time delivery', subtitle: 'last 14d', span: 1, position: 0,
    data: { value: '94.2', unit: '%', delta: 1.8, deltaLabel: 'vs last wk', spark: [90, 91, 89, 93, 95, 94, 96], good: 'up', foot: '12,840 shipments' } },
  { id: 'd1', key: 'carriermix', type: 'donut', title: 'Carrier mix', subtitle: 'Outbound volume', span: 1, position: 1,
    data: { segments: [{ name: 'Regional', value: 42 }, { name: 'National', value: 31 }, { name: 'LTL freight', value: 18 }, { name: 'Parcel', value: 9 }] } },
  { id: 'l1', key: 'revtrend', type: 'line', title: 'Revenue trend', subtitle: 'Last 12 months · USD', span: 2, position: 2,
    data: { labels: ['Jan','Feb','Mar','Apr','May','Jun'], series: [{ name: 'Actual', values: [280, 300, 320, 360, 400, 440], accent: true }, { name: 'Plan', values: [300, 312, 324, 336, 348, 360], dashed: true }], yfmt: 'usdK' } },
  { id: 'b1', key: 'invregion', type: 'bar', title: 'Inventory by region', subtitle: 'On-hand units · thousands', span: 2, position: 3,
    data: { labels: ['West','Midwest','South','NE','Intl'], values: [428, 386, 512, 274, 198], yfmt: 'plainK' } },
]
```

Add a cards section near the end of the returned JSX (before `<ToastHost/>`), rendered in a simple grid:
```tsx
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0,1fr))', gap: 18, alignItems: 'stretch' }}>
        {DEMO_CARDS.map((c) => (
          <CardShell key={c.id} card={c} aiBadge={c.id === 'k1'}
            onExpand={() => push('Fullscreen (Plan 4)', 'neutral')}
            onDuplicate={() => push('Duplicated (Plan 4)', 'ok')}
            onRemove={() => push('Removed (Plan 4)', 'neutral')} />
        ))}
      </div>
```

- [ ] **Step 8: Verify build + full suite**

Run: `cd ct_ui && npm run build`
Expected: clean (gallery compiles with the card section).

Run: `cd ct_ui && npm run test`
Expected: all pass.

- [ ] **Step 9: Commit**
```bash
git add ct_ui/src/components/cards/CardShell.tsx ct_ui/src/components/cards/cards.css ct_ui/src/components/cards/CardShell.test.tsx ct_ui/src/index.css ct_ui/src/App.tsx
git commit -m "feat(ct_ui): CardShell (header, drag handle, menu, AI badge) + card styles + gallery"
```

---

## Task 12: Full green — tests, build, lint

**Files:** none (verification only).

- [ ] **Step 1: Full Vitest suite**

Run: `cd ct_ui && npm run test`
Expected: ALL pass. New this plan: format (2), Sparkline (3), LineChart (2), BarChart (1), Donut (2), KpiCard (3), TableCard (2), FormCard (3), CardBody (4), CardShell (4) ≈ **26 new**, on top of Plan 2's 34 → ~60 total. No failures.

- [ ] **Step 2: Typecheck + build**

Run: `cd ct_ui && npm run build`
Expected: `tsc -b` + `vite build` succeed, no errors.

- [ ] **Step 3: Lint**

Run: `cd ct_ui && npm run lint`
Expected: no errors.

- [ ] **Step 4: Manual visual check (record result)**

Run `cd ct_ui && npm run dev`, open http://localhost:5174. Confirm: the four demo cards render (KPI with sparkline + green delta pill + AI badge; donut with legend + center %; line chart with accent area + dashed plan + legend + hover tooltip/guide; bar chart with hover highlight + value label); hovering a card reveals the drag handle; the ⋯ menu opens and the items toast; switching theme restyles the cards (radii/shadows/eyebrows). Stop the dev server.

- [ ] **Step 5: Commit (if any incidental fixes)**

```bash
git add -A
git commit -m "chore(ct_ui): charts + cards green (tests + build + lint)" || echo "nothing to commit"
```

---

## Self-Review (completed during planning)

**Spec coverage (design `03-cards-and-charts.md`):**
- Sparkline, Line/area, Bar, Donut chart primitives → Tasks 3–6 ✅
- KPI / Line / Bar / Donut / Table / Form card renderers → Tasks 7–10 ✅
- Card envelope + per-type data shapes → Task 1 (`types/card.ts`, matches backend `CardResponse`) ✅
- yfmt formatter (usdK/divK1/plainK) → Task 1 (`lib/format.ts`) ✅
- CardShell: drag handle (hover-revealed), type-icon chip, title + AI badge, subtitle, ⋯ menu (Open fullscreen / Duplicate / Refresh / Remove-danger) → Task 11 ✅
- Card-land entrance for `_new`; drag dim + accent drop outline; AI-badge border → Task 11 (CardShell styles/props) ✅
- Status pills (ok/low/out) + inline sparklines in tables → Task 8 ✅
- Form field types (text/number/date/textarea/select/segment), required `*`, validation toast, success panel + "Add another" → Task 9 ✅

**Deferred (correctly out of scope):** dnd wiring (CardShell takes `dragHandleProps`/flags; dnd-kit in Plan 4), ExpandModal (Plan 4 uses the Plan 2 `Modal` + `CardBody`), board grid + AddCardMenu + app shell (Plan 4), live data/refresh API (Plan 4), per-card menu "Refresh" hitting `PATCH /cards/:id` (Plan 4 supplies `onRefresh`).

**Placeholder scan:** none — all chart/card/shell code, CSS, and tests written out in full.

**Type consistency:** `Card`/`KpiData`/`LineData`/`BarData`/`DonutData`/`TableData`/`FormData`/`SeriesItem`/`DonutSegment`/`TableCol`/`FormField` (Task 1) are consumed by every renderer and `CardBody` (Tasks 7–11). `formatterFor` (Task 1) used by LineCard/BarCard (Task 10). `Pill`/`PillTone` (Plan 2) used by KpiCard (Task 7) + TableCard (Task 8). `Popover`+`triggerRef`, `Icon`/`IconName`, `IconButton`, `useToastStore` (Plan 2) used by CardShell (Task 11). `Sparkline` used by KpiCard + TableCard. `niceMax` is defined locally in both LineChart and BarChart (intentional small duplication — keeps each chart self-contained; not worth a shared module for one 4-line helper).

---

## Notes for Plan 4 (board + shell)

- **Render a card:** `<CardShell card={card} aiBadge={card.id === justAddedId} dragHandleProps={...} isDragging isDragOver onExpand onDuplicate onRemove onRefresh />`. The board supplies dnd-kit `useSortable` listeners/attributes as `dragHandleProps` and the `isDragging`/`isDragOver` flags. The drag handle is a native `<button type="button">`; dnd-kit's `attributes` include `role="button"` — when spreading them, strip `role` (and `aria-pressed`/`tabIndex` if present) to avoid a duplicate-role a11y collision, or pass only `listeners`. Set the `dragHandleProps` type to dnd-kit's `DraggableSyntheticListeners`/attributes shape at the call site.
- **Clear `_new`:** the board store must clear `card._new` after first mount (e.g. a short timeout or on the next board fetch), or the `card-land` animation + AI badge re-fire on reload.
- **Drag shadow:** CardShell adds the `is-dragging` class (CSS `.opcard-inner.is-dragging` uses `--shadow-drag !important` to beat the `:hover` shadow). Pass `isDragging` from `useSortable`.
- **ExpandModal** = the Plan 2 `Modal` wrapping `<CardBody card={card} />` (scale KPI 1.1× per design `07`).
- **Card data from the API:** `GET /api/v1/boards` returns `BoardResponse[]` whose `cards[]` match the `Card` type here (server `position`, no `_new`). The client sets `_new` locally when the assistant adds a card.
- **AddCardMenu** uses `.lib-pop` (ported in Plan 2) + `GET /api/v1/library`.
