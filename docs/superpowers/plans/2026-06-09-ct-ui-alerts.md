# ct_ui Alerts UI Implementation Plan (Plan 6 of 7)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the placeholder alerts bell in the app shell with a working alerts center — a navbar bell with an unread badge, a dropdown list, and a right-side drill-down detail drawer with recommended actions — backed by the existing `/alerts` API and per-user read state.

**Architecture:** Frontend-only slice. The backend is already complete: `GET /api/v1/alerts`, `PATCH /api/v1/alerts/read-all`, and `PATCH /api/v1/alerts/{id}/read` (per-user read state via the `alert_reads` table). We add a typed API layer, TanStack Query hooks with optimistic read-marking, a small set of presentational components under `components/alerts/`, and wire `<AlertsBell/>` into the `alertsSlot` that `App.tsx` already forwards to `TopNav`. We reuse the existing `Popover`, `Drawer` (focus trap via `useDialog`), `Sparkline`, `Icon`, `Button`, and the zustand toast store.

**Tech Stack:** React 19 + TypeScript, TanStack Query 5, zustand (toasts), plain CSS keyed off design tokens, Vitest + Testing Library + jsdom.

---

## Background / Context for the implementer

You are working in `ct_ui/` (a Vite React app; run all commands from `C:\Users\Daryl Fisher\develop\ct\ct_ui`). This is the 6th plan in a series; Plans 1–5 are merged. The app shell (top nav, left rail, settings, chat dock) already exists. `App.tsx` currently passes a **placeholder** to the nav:

```tsx
alertsSlot={<IconButton name="bell" label="Alerts" /> /* Plan 6 supplies the AlertsBell */}
```

Your job culminates in replacing that placeholder with the real `<AlertsBell/>`.

**Backend contract (already live — do NOT change the backend):**

- `GET /alerts` → `Alert[]`, each: `{ id, sev: 'high'|'med'|'low', icon, title, meta, time, unread, detail }`
  where `detail = { summary, stats: [string,string][], series: number[], seriesLabel, actions: string[] }`.
- `PATCH /alerts/read-all` → `{ status: 'ok' }` (marks every alert read for the current user).
- `PATCH /alerts/{id}/read` → `{ status: 'ok' }` (marks one alert read).

**Key reuse points (read these before starting):**

- `src/lib/api.ts` — `apiClient.get/post/patch/delete`. `patch(path)` with no body sends no body (correct for the read endpoints).
- `src/api/atlas.ts` — the endpoint module you extend. `src/api/atlas.test.ts` — its test style (spy on `apiClient`).
- `src/hooks/usePrefs.ts` and `src/hooks/useBoards.ts` — the hook pattern (query + mutation + `invalidateQueries`). `src/test/queryWrapper.tsx` exports `makeClient()` and `renderWithClient()`.
- `src/components/ui/Popover.tsx` — `{ onClose, triggerRef?, className?, role?, children }`. Ignores mousedowns on `triggerRef` so the trigger's own click toggles it. Closes on Escape + outside click.
- `src/components/ui/Drawer.tsx` — `{ open, onClose, title?, children, footer? }`. Renders a scrim + right-side `<aside role="dialog" aria-modal>` with `useDialog` focus trap, an `eyebrow` title + close button in `.drawer-head`, `.drawer-body scroll`, and an optional `.drawer-foot`. Slide-in animation built in.
- `src/components/charts/Sparkline.tsx` — `{ values, w?, h?, color?, fill?, strokeW? }`.
- `src/components/ui/Icon.tsx` — `Icon({ name: IconName, size?, stroke?, fill?, className?, style? })`. **`name` is the union `IconName`, not `string`.** The registry already includes `bell`, `chevronRight`, `chevronLeft`, `arrowRight`, `check`, `x`, plus all the seeded alert icons (`box`, `truck`, `alert`, etc.). Because `alert.icon` is a `string` from the API, pass it as `alert.icon as IconName` (seeded icons are guaranteed-valid registry names; an unknown name renders an empty path harmlessly).
- `src/components/ui/Button.tsx` — `Button({ variant: 'primary'|'outline'|'ghost', size?: 'sm'|'md' })`. The CSS classes `.btn-primary/.btn-outline/.btn-ghost` (+ `.sm`) already exist in `ui.css`. The alert action buttons in the prototype use these classes directly on `<button>` elements (not the `Button` component) so they can set `width:100%` + `justify-content:space-between` inline — follow that.
- `src/store/toast.ts` — `useToastStore((s) => s.push)`; `push(msg: string, kind?: 'ok'|'warn'|'neutral')`.
- Utility classes already defined globally: `.mono`, `.tnum`, `.eyebrow`, `.scroll`. CSS classes `.alerts-pop` and `.drawer*` already exist in `ui.css` — do NOT redefine them.

**Severity color mapping (port verbatim from the prototype):**

```
high → { label: 'High',   fg: 'oklch(0.55 0.17 25)', bg: 'var(--neg-soft)',  dot: 'var(--neg)' }
med  → { label: 'Medium', fg: 'oklch(0.52 0.13 70)', bg: 'var(--warn-soft)', dot: 'var(--warn)' }
low  → { label: 'Low',    fg: 'var(--text-soft)',    bg: 'var(--gray-100)',  dot: 'var(--gray-400)' }
```

**Intentional simplifications (don't "fix" these — they are scoped):**
- The detail drawer reuses the shared `Drawer`, whose head is `eyebrow("Alert detail") + close ✕`. The prototype additionally shows a left-side back-chevron; we omit it (close ✕ covers the same `onClose`). This keeps the focus-trap/scrim/animation DRY in one component.
- "View all activity →" in the dropdown footer is decorative (no handler), matching the prototype.
- Card values / alerts remain seeded (live data is a later slice).

---

## File Structure

| File | Responsibility |
|------|----------------|
| `src/types/alert.ts` (create) | `Alert` + `AlertDetail` interfaces |
| `src/api/atlas.ts` (modify) | add `listAlerts`, `markAllRead`, `markRead` |
| `src/hooks/useAlerts.ts` (create) | `useAlerts` query + `useMarkRead`/`useMarkAllRead` optimistic mutations |
| `src/components/alerts/severity.ts` (create) | `SEV` map + `sevOf`/`sevColor` helpers |
| `src/components/alerts/alerts.css` (create) | bell, badge, dropdown head/list/row/foot, stat grid |
| `src/components/alerts/AlertRow.tsx` (create) | one alert list row |
| `src/components/alerts/AlertsDropdown.tsx` (create) | the 380px popover (head + list + foot) |
| `src/components/alerts/AlertDetailDrawer.tsx` (create) | the drill-down drawer (title block + summary + stats + trend + actions) |
| `src/components/alerts/AlertsBell.tsx` (create) | container: bell + badge + open/selected state + data hooks + toasts |
| `src/App.tsx` (modify) | swap the placeholder `alertsSlot` for `<AlertsBell/>` |
| `src/index.css` (modify) | import `alerts.css` |

---

### Task 1: Alert types + API client methods

**Files:**
- Create: `src/types/alert.ts`
- Modify: `src/api/atlas.ts`
- Test: `src/api/atlas.test.ts`

- [ ] **Step 1: Create the types**

`src/types/alert.ts`:
```ts
export interface AlertDetail {
  summary: string
  stats: [string, string][]
  series: number[]
  seriesLabel: string
  actions: string[]
}

export interface Alert {
  id: string
  sev: 'high' | 'med' | 'low'
  icon: string
  title: string
  meta: string
  time: string
  unread: boolean
  detail: AlertDetail
}
```

- [ ] **Step 2: Add the failing API tests**

Append inside the `describe('atlasApi', ...)` block in `src/api/atlas.test.ts`:
```ts
  it('listAlerts GETs /alerts', async () => {
    const spy = vi.spyOn(apiClient, 'get').mockResolvedValue([])
    await atlasApi.listAlerts()
    expect(spy).toHaveBeenCalledWith('/alerts')
  })
  it('markAllRead PATCHes /alerts/read-all', async () => {
    const spy = vi.spyOn(apiClient, 'patch').mockResolvedValue({ status: 'ok' })
    await atlasApi.markAllRead()
    expect(spy).toHaveBeenCalledWith('/alerts/read-all')
  })
  it('markRead PATCHes /alerts/:id/read', async () => {
    const spy = vi.spyOn(apiClient, 'patch').mockResolvedValue({ status: 'ok' })
    await atlasApi.markRead('a1')
    expect(spy).toHaveBeenCalledWith('/alerts/a1/read')
  })
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `npx vitest run src/api/atlas.test.ts`
Expected: FAIL — `atlasApi.listAlerts is not a function` (and the other two).

- [ ] **Step 4: Add the API methods**

In `src/api/atlas.ts`, add the import and the three methods. The new import line:
```ts
import type { Alert } from '../types/alert'
```
Add these entries to the `atlasApi` object (e.g. after the `// prefs` group):
```ts
  // alerts
  listAlerts: () => apiClient.get<Alert[]>('/alerts'),
  markAllRead: () => apiClient.patch<{ status: string }>('/alerts/read-all'),
  markRead: (id: string) => apiClient.patch<{ status: string }>(`/alerts/${id}/read`),
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `npx vitest run src/api/atlas.test.ts`
Expected: PASS (all atlasApi cases, including the 3 new).

- [ ] **Step 6: Commit**

```bash
git add ct_ui/src/types/alert.ts ct_ui/src/api/atlas.ts ct_ui/src/api/atlas.test.ts
git commit -m "feat(ct_ui): alert types + atlasApi alert endpoints"
```

---

### Task 2: useAlerts hooks (query + optimistic read-marking)

**Files:**
- Create: `src/hooks/useAlerts.ts`
- Test: `src/hooks/useAlerts.test.tsx`

- [ ] **Step 1: Write the failing tests**

`src/hooks/useAlerts.test.tsx`:
```tsx
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { renderHook, waitFor, act } from '@testing-library/react'
import { QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { makeClient } from '../test/queryWrapper'
import { useAlerts, useMarkRead, useMarkAllRead } from './useAlerts'
import { atlasApi } from '../api/atlas'
import type { Alert } from '../types/alert'

function wrapper(client = makeClient()) {
  return ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

const A = (id: string, unread: boolean): Alert => ({
  id, sev: 'low', icon: 'alert', title: 't' + id, meta: 'm', time: '1m', unread,
  detail: { summary: '', stats: [], series: [1], seriesLabel: '', actions: [] },
})

beforeEach(() => vi.restoreAllMocks())

describe('useAlerts', () => {
  it('loads alerts', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue([A('a1', true)])
    const { result } = renderHook(() => useAlerts(), { wrapper: wrapper() })
    await waitFor(() => expect(result.current.data?.[0].id).toBe('a1'))
  })
})

describe('useMarkRead', () => {
  it('optimistically clears one alert unread flag and calls the API', async () => {
    const spy = vi.spyOn(atlasApi, 'markRead').mockResolvedValue({ status: 'ok' })
    const client = makeClient()
    client.setQueryData<Alert[]>(['alerts'], [A('a1', true), A('a2', true)])
    const { result } = renderHook(() => useMarkRead(), { wrapper: wrapper(client) })
    act(() => { result.current.mutate('a1') })
    await waitFor(() => {
      const data = client.getQueryData<Alert[]>(['alerts'])!
      expect(data.find((a) => a.id === 'a1')!.unread).toBe(false)
      expect(data.find((a) => a.id === 'a2')!.unread).toBe(true)
    })
    expect(spy).toHaveBeenCalledWith('a1')
  })
})

describe('useMarkAllRead', () => {
  it('optimistically clears every unread flag and calls the API', async () => {
    const spy = vi.spyOn(atlasApi, 'markAllRead').mockResolvedValue({ status: 'ok' })
    const client = makeClient()
    client.setQueryData<Alert[]>(['alerts'], [A('a1', true), A('a2', true)])
    const { result } = renderHook(() => useMarkAllRead(), { wrapper: wrapper(client) })
    act(() => { result.current.mutate() })
    await waitFor(() => {
      const data = client.getQueryData<Alert[]>(['alerts'])!
      expect(data.every((a) => !a.unread)).toBe(true)
    })
    expect(spy).toHaveBeenCalled()
  })
})
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `npx vitest run src/hooks/useAlerts.test.tsx`
Expected: FAIL — cannot find module `./useAlerts`.

- [ ] **Step 3: Implement the hooks**

`src/hooks/useAlerts.ts`:
```ts
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { atlasApi } from '../api/atlas'
import type { Alert } from '../types/alert'

const ALERTS = 'alerts'

export function useAlerts() {
  return useQuery({ queryKey: [ALERTS], queryFn: () => atlasApi.listAlerts() })
}

export function useMarkRead() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => atlasApi.markRead(id),
    onMutate: async (id: string) => {
      await qc.cancelQueries({ queryKey: [ALERTS] })
      const prev = qc.getQueryData<Alert[]>([ALERTS])
      if (prev) qc.setQueryData<Alert[]>([ALERTS], prev.map((a) => (a.id === id ? { ...a, unread: false } : a)))
      return { prev }
    },
    onError: (_e, _id, ctx) => { if (ctx?.prev) qc.setQueryData([ALERTS], ctx.prev) },
    onSettled: () => { qc.invalidateQueries({ queryKey: [ALERTS] }) },
  })
}

export function useMarkAllRead() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => atlasApi.markAllRead(),
    onMutate: async () => {
      await qc.cancelQueries({ queryKey: [ALERTS] })
      const prev = qc.getQueryData<Alert[]>([ALERTS])
      if (prev) qc.setQueryData<Alert[]>([ALERTS], prev.map((a) => ({ ...a, unread: false })))
      return { prev }
    },
    onError: (_e, _v, ctx) => { if (ctx?.prev) qc.setQueryData([ALERTS], ctx.prev) },
    onSettled: () => { qc.invalidateQueries({ queryKey: [ALERTS] }) },
  })
}
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `npx vitest run src/hooks/useAlerts.test.tsx`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add ct_ui/src/hooks/useAlerts.ts ct_ui/src/hooks/useAlerts.test.tsx
git commit -m "feat(ct_ui): useAlerts hooks with optimistic read-marking"
```

---

### Task 3: Severity helper + alerts.css

**Files:**
- Create: `src/components/alerts/severity.ts`
- Test: `src/components/alerts/severity.test.ts`
- Create: `src/components/alerts/alerts.css`
- Modify: `src/index.css`

- [ ] **Step 1: Write the failing test**

`src/components/alerts/severity.test.ts`:
```ts
import { describe, it, expect } from 'vitest'
import { SEV, sevOf, sevColor } from './severity'

describe('severity', () => {
  it('maps known severities to their token set', () => {
    expect(sevOf('high')).toBe(SEV.high)
    expect(sevOf('med')).toBe(SEV.med)
    expect(sevOf('low')).toBe(SEV.low)
  })
  it('falls back to low for an unknown severity', () => {
    expect(sevOf('bogus')).toBe(SEV.low)
  })
  it('colors the trend chart by severity', () => {
    expect(sevColor('high')).toBe('var(--neg)')
    expect(sevColor('med')).toBe('var(--warn)')
    expect(sevColor('low')).toBe('var(--accent)')
  })
})
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `npx vitest run src/components/alerts/severity.test.ts`
Expected: FAIL — cannot find module `./severity`.

- [ ] **Step 3: Implement the helper**

`src/components/alerts/severity.ts`:
```ts
export interface Sev { label: string; fg: string; bg: string; dot: string }

export const SEV: Record<'high' | 'med' | 'low', Sev> = {
  high: { label: 'High', fg: 'oklch(0.55 0.17 25)', bg: 'var(--neg-soft)', dot: 'var(--neg)' },
  med: { label: 'Medium', fg: 'oklch(0.52 0.13 70)', bg: 'var(--warn-soft)', dot: 'var(--warn)' },
  low: { label: 'Low', fg: 'var(--text-soft)', bg: 'var(--gray-100)', dot: 'var(--gray-400)' },
}

export function sevOf(sev: string): Sev {
  return SEV[sev as keyof typeof SEV] ?? SEV.low
}

/** Stroke color for the trend sparkline in the detail drawer. */
export function sevColor(sev: string): string {
  return sev === 'high' ? 'var(--neg)' : sev === 'med' ? 'var(--warn)' : 'var(--accent)'
}
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `npx vitest run src/components/alerts/severity.test.ts`
Expected: PASS (3 tests).

- [ ] **Step 5: Create the stylesheet (port verbatim; do NOT redefine `.alerts-pop` or `.drawer*`)**

`src/components/alerts/alerts.css`:
```css
/* ---------- alerts bell + badge ---------- */
.bell-btn { position: relative; width: 34px; height: 34px; border-radius: var(--radius-sm); border: none; background: transparent; color: var(--text-soft); display: grid; place-items: center; transition: background .14s, color .14s; }
.bell-btn:hover { background: var(--gray-100); color: var(--text); }
.bell-btn.has-unread { color: var(--text); }
.bell-badge {
  position: absolute; top: 2px; right: 2px; min-width: 16px; height: 16px; padding: 0 4px; border-radius: 999px;
  background: var(--neg); color: #fff; font-size: 10px; font-weight: 700; display: grid; place-items: center;
  border: 2px solid var(--surface); font-family: var(--font-mono);
}

/* ---------- alerts dropdown (uses the shared .alerts-pop shell from ui.css) ---------- */
.alerts-pop-head { display: flex; align-items: center; justify-content: space-between; padding: 13px 14px; border-bottom: 1px solid var(--border); }
.alerts-list { max-height: 380px; overflow-y: auto; padding: 5px; }
.alert-row { display: flex; align-items: center; gap: 11px; width: 100%; padding: 10px; border: none; background: transparent; border-radius: var(--radius-sm); text-align: left; transition: background .12s; cursor: pointer; }
.alert-row:hover { background: var(--gray-100); }
.alerts-pop-foot { display: flex; align-items: center; justify-content: center; gap: 7px; width: 100%; padding: 12px; border: none; border-top: 1px solid var(--border); background: var(--surface-2); color: var(--accent-strong); font-size: 13px; font-weight: 600; cursor: pointer; }
.alerts-pop-foot:hover { background: var(--accent-softer); }

/* ---------- alert detail drawer (uses the shared .drawer* shell from ui.css) ---------- */
.stat-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 16px; }
.stat-cell { border: 1px solid var(--border); border-radius: var(--radius-sm); padding: 11px 13px; background: var(--surface-2); }
```

- [ ] **Step 6: Import the stylesheet**

In `src/index.css`, add after the shell import line:
```css
@import './components/alerts/alerts.css';
```

- [ ] **Step 7: Verify the build picks up the CSS**

Run: `npm run build`
Expected: clean build (CSS bundle grows slightly).

- [ ] **Step 8: Commit**

```bash
git add ct_ui/src/components/alerts/severity.ts ct_ui/src/components/alerts/severity.test.ts ct_ui/src/components/alerts/alerts.css ct_ui/src/index.css
git commit -m "feat(ct_ui): alert severity helper + alerts styles"
```

---

### Task 4: AlertRow + AlertsDropdown

**Files:**
- Create: `src/components/alerts/AlertRow.tsx`
- Create: `src/components/alerts/AlertsDropdown.tsx`
- Test: `src/components/alerts/AlertsDropdown.test.tsx`

- [ ] **Step 1: Write the failing test**

`src/components/alerts/AlertsDropdown.test.tsx`:
```tsx
import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AlertsDropdown } from './AlertsDropdown'
import type { Alert } from '../../types/alert'

const A = (id: string, title: string, unread: boolean): Alert => ({
  id, sev: 'high', icon: 'alert', title, meta: 'Inventory · DC-South', time: '8m ago', unread,
  detail: { summary: '', stats: [], series: [1, 2], seriesLabel: '', actions: [] },
})
const ALERTS = [A('a1', 'Stockout risk', true), A('a2', 'Fill-rate dip', false)]

function props(over = {}) {
  return {
    alerts: ALERTS, unread: 1,
    onOpenAlert: vi.fn(), onMarkAllRead: vi.fn(), onClose: vi.fn(),
    ...over,
  }
}

describe('AlertsDropdown', () => {
  it('renders the header with the new-count chip and all rows', () => {
    render(<AlertsDropdown {...props()} />)
    expect(screen.getByText('Alerts')).toBeInTheDocument()
    expect(screen.getByText('1 new')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Stockout risk/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Fill-rate dip/ })).toBeInTheDocument()
  })
  it('opens an alert when its row is clicked', async () => {
    const p = props()
    render(<AlertsDropdown {...p} />)
    await userEvent.click(screen.getByRole('button', { name: /Stockout risk/ }))
    expect(p.onOpenAlert).toHaveBeenCalledWith('a1')
  })
  it('fires mark-all-read', async () => {
    const p = props()
    render(<AlertsDropdown {...p} />)
    await userEvent.click(screen.getByRole('button', { name: /Mark all read/ }))
    expect(p.onMarkAllRead).toHaveBeenCalled()
  })
  it('hides the new-count chip when there are no unread', () => {
    render(<AlertsDropdown {...props({ unread: 0 })} />)
    expect(screen.queryByText(/new/)).not.toBeInTheDocument()
  })
})
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `npx vitest run src/components/alerts/AlertsDropdown.test.tsx`
Expected: FAIL — cannot find module `./AlertsDropdown`.

- [ ] **Step 3: Implement `AlertRow`**

`src/components/alerts/AlertRow.tsx`:
```tsx
import { Icon, type IconName } from '../ui/Icon'
import { sevOf } from './severity'
import type { Alert } from '../../types/alert'

export function AlertRow({ alert, onOpen }: { alert: Alert; onOpen: () => void }) {
  const s = sevOf(alert.sev)
  return (
    <button type="button" className="alert-row" onClick={onOpen}>
      <span style={{ position: 'relative', flex: 'none' }}>
        <span style={{ width: 32, height: 32, borderRadius: 9, background: s.bg, color: s.fg, display: 'grid', placeItems: 'center' }}>
          <Icon name={alert.icon as IconName} size={16} />
        </span>
        {alert.unread && (
          <span style={{ position: 'absolute', top: -2, right: -2, width: 8, height: 8, borderRadius: 999, background: 'var(--accent)', border: '2px solid var(--surface)' }} />
        )}
      </span>
      <div style={{ minWidth: 0, flex: 1 }}>
        <div style={{ fontSize: 13, fontWeight: alert.unread ? 600 : 500, lineHeight: 1.35, textWrap: 'pretty' }}>{alert.title}</div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 7, marginTop: 3, fontSize: 11, color: 'var(--text-faint)' }}>
          <span style={{ width: 5, height: 5, borderRadius: 999, background: s.dot }} />
          <span>{alert.meta}</span><span>·</span><span className="mono">{alert.time}</span>
        </div>
      </div>
      <Icon name="chevronRight" size={15} style={{ color: 'var(--text-faint)', flex: 'none', alignSelf: 'center' }} />
    </button>
  )
}
```

- [ ] **Step 4: Implement `AlertsDropdown`**

`src/components/alerts/AlertsDropdown.tsx`:
```tsx
import type { RefObject } from 'react'
import { Popover } from '../ui/Popover'
import { Icon } from '../ui/Icon'
import { AlertRow } from './AlertRow'
import type { Alert } from '../../types/alert'

export function AlertsDropdown({ alerts, unread, onOpenAlert, onMarkAllRead, onClose, triggerRef }: {
  alerts: Alert[]
  unread: number
  onOpenAlert: (id: string) => void
  onMarkAllRead: () => void
  onClose: () => void
  triggerRef?: RefObject<HTMLElement | null>
}) {
  return (
    <Popover onClose={onClose} triggerRef={triggerRef} role="dialog" className="alerts-pop">
      <div className="alerts-pop-head">
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <span style={{ fontSize: 14, fontWeight: 700 }}>Alerts</span>
          {unread > 0 && (
            <span style={{ fontSize: 11, fontWeight: 600, color: 'var(--accent)', background: 'var(--accent-soft)', padding: '1px 7px', borderRadius: 999 }}>{unread} new</span>
          )}
        </div>
        <button type="button" className="btn-ghost sm" onClick={onMarkAllRead}>Mark all read</button>
      </div>
      <div className="alerts-list scroll">
        {alerts.map((a) => <AlertRow key={a.id} alert={a} onOpen={() => onOpenAlert(a.id)} />)}
      </div>
      <button type="button" className="alerts-pop-foot">View all activity<Icon name="arrowRight" size={14} /></button>
    </Popover>
  )
}
```

- [ ] **Step 5: Run the test to verify it passes**

Run: `npx vitest run src/components/alerts/AlertsDropdown.test.tsx`
Expected: PASS (4 tests).

- [ ] **Step 6: Commit**

```bash
git add ct_ui/src/components/alerts/AlertRow.tsx ct_ui/src/components/alerts/AlertsDropdown.tsx ct_ui/src/components/alerts/AlertsDropdown.test.tsx
git commit -m "feat(ct_ui): AlertRow + AlertsDropdown"
```

---

### Task 5: AlertDetailDrawer

**Files:**
- Create: `src/components/alerts/AlertDetailDrawer.tsx`
- Test: `src/components/alerts/AlertDetailDrawer.test.tsx`

- [ ] **Step 1: Write the failing test**

`src/components/alerts/AlertDetailDrawer.test.tsx`:
```tsx
import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AlertDetailDrawer } from './AlertDetailDrawer'
import type { Alert } from '../../types/alert'

const ALERT: Alert = {
  id: 'a1', sev: 'high', icon: 'alert', title: 'Stockout risk on SKU-1182',
  meta: 'Inventory · DC-South', time: '8m ago', unread: true,
  detail: {
    summary: 'Projected to stock out in 3 days at current outbound rate.',
    stats: [['On hand', '1,204'], ['Daily out', '410'], ['Days left', '2.9'], ['Open POs', '1']],
    series: [10, 8, 6, 5, 3], seriesLabel: 'Projected on-hand (7d)',
    actions: ['Expedite PO #44120', 'Acknowledge', 'Dismiss'],
  },
}

describe('AlertDetailDrawer', () => {
  it('renders nothing when alert is null', () => {
    const { container } = render(<AlertDetailDrawer alert={null} onClose={vi.fn()} onAction={vi.fn()} />)
    expect(container.querySelector('.drawer')).toBeNull()
  })
  it('renders the title block, severity pill, summary, stats and actions', () => {
    render(<AlertDetailDrawer alert={ALERT} onClose={vi.fn()} onAction={vi.fn()} />)
    expect(screen.getByRole('heading', { name: /Stockout risk on SKU-1182/ })).toBeInTheDocument()
    expect(screen.getByText(/High severity/)).toBeInTheDocument()
    expect(screen.getByText(/Projected to stock out/)).toBeInTheDocument()
    expect(screen.getByText('On hand')).toBeInTheDocument()
    expect(screen.getByText('1,204')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Expedite PO #44120/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Acknowledge/ })).toBeInTheDocument()
  })
  it('fires onAction(label, true) for the primary and (label, false) for secondary', async () => {
    const onAction = vi.fn()
    render(<AlertDetailDrawer alert={ALERT} onClose={vi.fn()} onAction={onAction} />)
    await userEvent.click(screen.getByRole('button', { name: /Expedite PO #44120/ }))
    expect(onAction).toHaveBeenCalledWith('Expedite PO #44120', true)
    await userEvent.click(screen.getByRole('button', { name: /Dismiss/ }))
    expect(onAction).toHaveBeenCalledWith('Dismiss', false)
  })
})
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `npx vitest run src/components/alerts/AlertDetailDrawer.test.tsx`
Expected: FAIL — cannot find module `./AlertDetailDrawer`.

- [ ] **Step 3: Implement `AlertDetailDrawer`**

`src/components/alerts/AlertDetailDrawer.tsx`:
```tsx
import { Drawer } from '../ui/Drawer'
import { Icon, type IconName } from '../ui/Icon'
import { Sparkline } from '../charts/Sparkline'
import { sevOf, sevColor } from './severity'
import type { Alert } from '../../types/alert'

export function AlertDetailDrawer({ alert, onClose, onAction }: {
  alert: Alert | null
  onClose: () => void
  onAction: (label: string, primary: boolean) => void
}) {
  if (!alert) return null
  const s = sevOf(alert.sev)
  const footer = (
    <>
      <div className="eyebrow" style={{ fontSize: 11, color: 'var(--text-faint)', marginBottom: 9 }}>Recommended actions</div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 7 }}>
        {alert.detail.actions.map((act, i) => (
          <button
            key={act} type="button" className={i === 0 ? 'btn-primary' : 'btn-outline'}
            style={{ width: '100%', justifyContent: 'space-between' }}
            onClick={() => onAction(act, i === 0)}
          >
            {act}<Icon name={i === 0 ? 'arrowRight' : 'check'} size={15} stroke={2} />
          </button>
        ))}
      </div>
    </>
  )
  return (
    <Drawer open onClose={onClose} title="Alert detail" footer={footer}>
      <div style={{ display: 'flex', gap: 12, alignItems: 'flex-start' }}>
        <span style={{ width: 40, height: 40, borderRadius: 11, background: s.bg, color: s.fg, display: 'grid', placeItems: 'center', flex: 'none' }}>
          <Icon name={alert.icon as IconName} size={20} />
        </span>
        <div>
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, background: s.bg, color: s.fg, padding: '2px 8px', borderRadius: 999, fontSize: 11, fontWeight: 700 }}>
            <span style={{ width: 6, height: 6, borderRadius: 999, background: s.dot }} />{s.label} severity
          </span>
          <h2 style={{ margin: '8px 0 0', fontSize: 17, fontWeight: 700, letterSpacing: '-0.01em', lineHeight: 1.3, textWrap: 'balance' }}>{alert.title}</h2>
          <div style={{ fontSize: 12, color: 'var(--text-faint)', marginTop: 5 }}>{alert.meta} · {alert.time}</div>
        </div>
      </div>

      <p style={{ fontSize: 13.5, lineHeight: 1.6, color: 'var(--text-soft)', marginTop: 16, textWrap: 'pretty' }}>{alert.detail.summary}</p>

      <div className="stat-grid">
        {alert.detail.stats.map(([k, v]) => (
          <div key={k} className="stat-cell">
            <div className="eyebrow" style={{ fontSize: 11, color: 'var(--text-faint)' }}>{k}</div>
            <div className="tnum" style={{ fontSize: 19, fontWeight: 700, marginTop: 3 }}>{v}</div>
          </div>
        ))}
      </div>

      <div style={{ marginTop: 18 }}>
        <div className="eyebrow" style={{ fontSize: 11, color: 'var(--text-faint)', marginBottom: 8 }}>{alert.detail.seriesLabel}</div>
        <div style={{ border: '1px solid var(--border)', borderRadius: 'var(--radius)', padding: 14, background: 'var(--surface-2)' }}>
          <Sparkline values={alert.detail.series} w={360} h={70} color={sevColor(alert.sev)} />
        </div>
      </div>
    </Drawer>
  )
}
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `npx vitest run src/components/alerts/AlertDetailDrawer.test.tsx`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add ct_ui/src/components/alerts/AlertDetailDrawer.tsx ct_ui/src/components/alerts/AlertDetailDrawer.test.tsx
git commit -m "feat(ct_ui): AlertDetailDrawer (summary, stats, trend, actions)"
```

---

### Task 6: AlertsBell container + wire into App

**Files:**
- Create: `src/components/alerts/AlertsBell.tsx`
- Test: `src/components/alerts/AlertsBell.test.tsx`
- Modify: `src/App.tsx`

- [ ] **Step 1: Write the failing test**

`src/components/alerts/AlertsBell.test.tsx`:
```tsx
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithClient } from '../../test/queryWrapper'
import { AlertsBell } from './AlertsBell'
import { atlasApi } from '../../api/atlas'
import type { Alert } from '../../types/alert'

const A = (id: string, title: string, unread: boolean): Alert => ({
  id, sev: 'high', icon: 'alert', title, meta: 'Inventory · DC-South', time: '8m ago', unread,
  detail: {
    summary: 'sum', stats: [['On hand', '1,204']], series: [3, 2, 1],
    seriesLabel: 'trend', actions: ['Expedite', 'Dismiss'],
  },
})

beforeEach(() => vi.restoreAllMocks())

describe('AlertsBell', () => {
  it('shows the unread count badge', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue([A('a1', 'Stockout risk', true), A('a2', 'Lane delay', true)])
    renderWithClient(<AlertsBell />)
    expect(await screen.findByText('2')).toBeInTheDocument()
  })
  it('opens the dropdown, opens an alert (marking it read), and shows the drawer', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue([A('a1', 'Stockout risk', true)])
    const markRead = vi.spyOn(atlasApi, 'markRead').mockResolvedValue({ status: 'ok' })
    renderWithClient(<AlertsBell />)
    await screen.findByText('1')
    await userEvent.click(screen.getByRole('button', { name: /Alerts/ }))
    await userEvent.click(screen.getByRole('button', { name: /Stockout risk/ }))
    await waitFor(() => expect(markRead).toHaveBeenCalledWith('a1'))
    expect(screen.getByRole('heading', { name: /Stockout risk/ })).toBeInTheDocument()
  })
  it('marks all read from the dropdown', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue([A('a1', 'Stockout risk', true)])
    const markAll = vi.spyOn(atlasApi, 'markAllRead').mockResolvedValue({ status: 'ok' })
    renderWithClient(<AlertsBell />)
    await screen.findByText('1')
    await userEvent.click(screen.getByRole('button', { name: /Alerts/ }))
    await userEvent.click(screen.getByRole('button', { name: /Mark all read/ }))
    await waitFor(() => expect(markAll).toHaveBeenCalled())
  })
})
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `npx vitest run src/components/alerts/AlertsBell.test.tsx`
Expected: FAIL — cannot find module `./AlertsBell`.

- [ ] **Step 3: Implement `AlertsBell`**

`src/components/alerts/AlertsBell.tsx`:
```tsx
import { useRef, useState } from 'react'
import { useAlerts, useMarkAllRead, useMarkRead } from '../../hooks/useAlerts'
import { useToastStore } from '../../store/toast'
import { Icon } from '../ui/Icon'
import { AlertsDropdown } from './AlertsDropdown'
import { AlertDetailDrawer } from './AlertDetailDrawer'

export function AlertsBell() {
  const { data: alerts = [] } = useAlerts()
  const markAllRead = useMarkAllRead()
  const markRead = useMarkRead()
  const push = useToastStore((s) => s.push)
  const [open, setOpen] = useState(false)
  const [openId, setOpenId] = useState<string | null>(null)
  const bellRef = useRef<HTMLButtonElement>(null)

  const unread = alerts.filter((a) => a.unread).length
  const active = alerts.find((a) => a.id === openId) ?? null

  const openAlert = (id: string) => {
    setOpenId(id)
    setOpen(false)
    markRead.mutate(id)
  }
  const onAction = (label: string, primary: boolean) => {
    push(label + (primary ? ' — initiated' : ' ✓'), 'ok')
    if (!primary) setOpenId(null)
  }

  return (
    <div style={{ position: 'relative' }}>
      <button
        ref={bellRef} type="button" className={'bell-btn' + (unread ? ' has-unread' : '')}
        onClick={() => setOpen((o) => !o)} aria-label="Alerts" title="Alerts"
      >
        <Icon name="bell" size={18} />
        {unread > 0 && <span className="bell-badge">{unread}</span>}
      </button>
      {open && (
        <AlertsDropdown
          alerts={alerts} unread={unread} triggerRef={bellRef}
          onOpenAlert={openAlert}
          onMarkAllRead={() => { markAllRead.mutate(); setOpen(false) }}
          onClose={() => setOpen(false)}
        />
      )}
      <AlertDetailDrawer alert={active} onClose={() => setOpenId(null)} onAction={onAction} />
    </div>
  )
}
```

Note on the `bellRef` type: `useRef<HTMLButtonElement>(null)` passed to `triggerRef?: RefObject<HTMLElement | null>` mirrors exactly how `TopNav` passes its `settingsAnchor` (`useRef<HTMLDivElement>`) to `SettingsPopover` — that compiles, so this does too.

- [ ] **Step 4: Run the test to verify it passes**

Run: `npx vitest run src/components/alerts/AlertsBell.test.tsx`
Expected: PASS (3 tests).

- [ ] **Step 5: Wire into `App.tsx`**

In `src/App.tsx`:
1. Replace the `IconButton` import usage for alerts. Add the import:
```tsx
import { AlertsBell } from './components/alerts/AlertsBell'
```
2. Change the `alertsSlot` prop on `<AppShell>` from:
```tsx
        alertsSlot={<IconButton name="bell" label="Alerts" /> /* Plan 6 supplies the AlertsBell */}
```
to:
```tsx
        alertsSlot={<AlertsBell />}
```
3. **Remove the now-unused `IconButton` import** from `App.tsx` if it is no longer referenced anywhere else in the file (it was only used for the alerts placeholder). The build's `noUnusedLocals` will flag it if you miss it — verify in Step 6.

- [ ] **Step 6: Verify build + full suite + lint**

Run: `npm run build`
Expected: clean (no unused-import errors — confirm `IconButton` was removed from `App.tsx` if unused).
Run: `npm run test`
Expected: all pass.
Run: `npm run lint`
Expected: clean.

- [ ] **Step 7: Commit**

```bash
git add ct_ui/src/components/alerts/AlertsBell.tsx ct_ui/src/components/alerts/AlertsBell.test.tsx ct_ui/src/App.tsx
git commit -m "feat(ct_ui): wire the AlertsBell into the app shell"
```

---

### Task 7: Final full-green verification

**Files:** none (verification only)

- [ ] **Step 1: Run the full test suite**

Run: `npm run test`
Expected: all test files pass (the existing ~106 plus the new alert tests: atlasApi +3, useAlerts 3, severity 3, AlertsDropdown 4, AlertDetailDrawer 3, AlertsBell 3).

- [ ] **Step 2: Build**

Run: `npm run build`
Expected: clean, no TypeScript errors.

- [ ] **Step 3: Lint**

Run: `npm run lint`
Expected: clean.

- [ ] **Step 4: Report**

Report the final test count, build status, and lint status. No commit (nothing changed).

---

## Self-Review (completed by plan author)

**Spec coverage:** Bell + unread badge (Task 6) ✓; dropdown with head/new-chip/mark-all/list/foot (Task 4) ✓; AlertRow with severity chip, unread dot, meta, chevron (Task 4) ✓; drill-down drawer with title block, severity pill, summary, 2×2 stat grid, severity-colored trend, recommended-action buttons (Task 5) ✓; open-marks-read + mark-all-read with per-user state via the existing API (Tasks 2 + 6) ✓; action toasts, secondary actions close the drawer (Task 6) ✓; Esc/scrim/close drawer (reused `Drawer`) ✓; severity→color mapping (Task 3) ✓.

**Placeholder scan:** No TBD/TODO. Every code step is complete and runnable.

**Type consistency:** `Alert`/`AlertDetail` defined in Task 1 and used unchanged throughout. `atlasApi.listAlerts/markAllRead/markRead` defined in Task 1, consumed in Task 2. Hook names `useAlerts/useMarkRead/useMarkAllRead` consistent across Tasks 2 and 6. `sevOf/sevColor/SEV` defined in Task 3, consumed in Tasks 4 and 5. Component prop shapes (`AlertRow{alert,onOpen}`, `AlertsDropdown{alerts,unread,onOpenAlert,onMarkAllRead,onClose,triggerRef}`, `AlertDetailDrawer{alert,onClose,onAction}`) match their call sites in `AlertsBell`. `Icon name` correctly cast from `string` to `IconName` wherever `alert.icon` is used.

**Deviations from prototype (intentional, noted inline):** no back-chevron in the drawer head (shared `Drawer` provides eyebrow + close); "View all activity" footer is decorative. Read-marking is optimistic (snappier badge) rather than the prototype's synchronous local state.
