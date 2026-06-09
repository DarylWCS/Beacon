# ct_ui Data Layer + Board Implementation Plan (Plan 4 of 7)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Wire `ct_ui` to the live `ct_api` backend — an API client + TanStack Query hooks for boards/cards/library/prefs — and build the **Board** (toolbar + responsive grid of `CardShell`s, dnd-kit reordering, AddCardMenu library popover, ExpandModal fullscreen, and add/remove/duplicate/refresh) so a manager can load and edit a real board whose layout persists across reload.

**Architecture:** A thin `apiClient` fetch wrapper (mirroring `ct_config`) + an `atlasApi` module mapping the `/api/v1` board/card/library/prefs endpoints, consumed through TanStack Query `useX` hooks (queries + mutations that invalidate the boards cache). The `Board` renders `CardShell` (Plan 3) per card; reordering uses `@dnd-kit/sortable` (a `SortableCard` wrapper feeds dnd-kit's listeners into `CardShell`'s `dragHandleProps`), persisted via `PATCH /boards/:id/cards`. Card actions call mutations; toasts use the Plan 2 store. The full app shell (nav, rail, prefs) is Plan 5 — here the Board mounts in a minimal host with a temporary board switcher.

**Tech Stack:** React 19, TypeScript, TanStack Query 5, `@dnd-kit/core` + `@dnd-kit/sortable` + `@dnd-kit/utilities` (new), Vitest + @testing-library/react + jsdom. Builds on Plans 1-3 (backend `/api/v1`, `Card`/`CardBody`/`CardShell`, `Modal`/`Popover`/`Icon`/toast).

**Spec:** `docs/superpowers/specs/2026-06-09-ct-ui-atlas-ops-design.md` (§4 API surface + state/data model `06`; board interactions `07`). Backend (Plan 1) endpoints live under `/api/v1`. Card-rendering layer (Plan 3) is merged.

> **Source-of-fidelity:** `Managers UI/design_handoff_atlas_ops/source/board.jsx` (Board/AddCardMenu/ExpandModal), `.../components.css` (`.board-*`, `.lib-*`), design docs `06`/`07`. The prototype uses native HTML5 DnD + in-memory state; we use **dnd-kit + the live API** (the handoff explicitly calls for both).

---

## Decisions

- **dnd-kit, not native HTML5 DnD** (handoff requirement: keyboard + touch accessible). A `SortableCard` wrapper adapts `useSortable` → `CardShell`'s `dragHandleProps`/`isDragging`; reorder persists to `PATCH /boards/:id/cards` with the full dense `0..n-1` ordering.
- **Optimistic-free first cut:** mutations invalidate the `['boards']` query and refetch (matches `ct_config`'s hook pattern). Optimistic reorder is a possible later refinement; correctness first.
- **`_new`/AI badge** is client state (the assistant in Plan 6 sets it). Not used here except the type carries it.
- **Toasts** via `useToastStore` (Plan 2). **No `onToast` prop threading.**
- **Minimal host** for this plan: `App` loads boards, renders the first (or a temporary `<select>` board switcher), and mounts `<Board>`. Plan 5 replaces it with the real shell. The Plan 3 primitives gallery is removed from `App` (it served Plans 2-3; its job is done).
- **Prefs** read/write hooks are built here (small, and the board grid's dot-grid/density read from prefs later) but the **Settings UI** is Plan 5. We DO apply the persisted theme on boot (so the app isn't stuck on defaults).

## File Structure

**Create (under `ct_ui/src/`):**
- `types/board.ts` — `Board`, `LibraryItem`, `LibraryGroup`, `Prefs`, `PrefsUpdate`, `ReorderItem`
- `lib/api.ts` — `apiClient` fetch wrapper (ported from ct_config)
- `api/atlas.ts` — `atlasApi` endpoint module (boards/cards/library/prefs)
- `hooks/useBoards.ts` — board/card query + mutation hooks
- `hooks/usePrefs.ts` — prefs query + update hook
- `lib/reorder.ts` — `reorderCards(cards, activeId, overId)` pure helper
- `test/queryWrapper.tsx` — `renderWithClient` test util (QueryClientProvider)
- `components/board/AddCardMenu.tsx`, `ExpandModal.tsx`, `SortableCard.tsx`, `Board.tsx`, `board.css`
- Tests beside each new unit.

**Modify:**
- `ct_ui/package.json` — add the three `@dnd-kit/*` deps
- `ct_ui/src/index.css` — `@import './components/board/board.css';`
- `ct_ui/src/main.tsx` — set the QueryClient base + apply prefs theme on boot (small)
- `ct_ui/src/App.tsx` — replace the primitives gallery with the board host

---

## Task 1: Board/prefs/library types + API client

**Files:** create `ct_ui/src/types/board.ts`, `ct_ui/src/lib/api.ts`, `ct_ui/src/lib/api.test.ts`.

- [ ] **Step 1: Write the failing test** — `ct_ui/src/lib/api.test.ts`:
```ts
import { describe, it, expect, vi, afterEach } from 'vitest'
import { apiClient } from './api'

afterEach(() => vi.unstubAllGlobals())

function mockFetch(status: number, body: unknown) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(
    status === 204 ? null : JSON.stringify(body),
    { status, headers: { 'Content-Type': 'application/json' } },
  )))
}

describe('apiClient', () => {
  it('GET parses JSON from /api/v1', async () => {
    mockFetch(200, [{ id: 'b1' }])
    const out = await apiClient.get<{ id: string }[]>('/boards')
    expect(out).toEqual([{ id: 'b1' }])
    expect(fetch).toHaveBeenCalledWith('/api/v1/boards', expect.objectContaining({ method: 'GET' }))
  })
  it('POST sends a JSON body', async () => {
    mockFetch(201, { id: 'b2', name: 'X' })
    const out = await apiClient.post<{ id: string }>('/boards', { name: 'X' })
    expect(out).toEqual({ id: 'b2', name: 'X' })
    const [, opts] = (fetch as unknown as ReturnType<typeof vi.fn>).mock.calls[0]
    expect(opts.method).toBe('POST')
    expect(JSON.parse(opts.body)).toEqual({ name: 'X' })
  })
  it('DELETE tolerates 204 with no body', async () => {
    mockFetch(204, null)
    await expect(apiClient.delete('/cards/x')).resolves.toBeUndefined()
  })
  it('throws the detail message on error', async () => {
    mockFetch(404, { detail: 'Board not found' })
    await expect(apiClient.get('/boards/nope')).rejects.toThrow('Board not found')
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/lib/api.test.ts`
Expected: FAIL — cannot resolve `./api`.

- [ ] **Step 3: Implement `ct_ui/src/lib/api.ts`** (ported from `ct_config/src/api/client.ts`):
```ts
const BASE_URL = import.meta.env.VITE_API_URL || '/api/v1'

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const options: RequestInit = { method, headers: { 'Content-Type': 'application/json' } }
  if (body !== undefined) options.body = JSON.stringify(body)

  const response = await fetch(`${BASE_URL}${path}`, options)
  if (!response.ok) {
    let message = `Request failed with status ${response.status}`
    try {
      const err = await response.json()
      if (err.detail) message = typeof err.detail === 'string' ? err.detail : JSON.stringify(err.detail)
    } catch { /* use default */ }
    throw new Error(message)
  }
  if (response.status === 204) return undefined as T
  return response.json()
}

export const apiClient = {
  get: <T>(path: string) => request<T>('GET', path),
  post: <T>(path: string, body?: unknown) => request<T>('POST', path, body),
  patch: <T>(path: string, body?: unknown) => request<T>('PATCH', path, body),
  delete: (path: string) => request<void>('DELETE', path),
}
```

- [ ] **Step 4: Implement `ct_ui/src/types/board.ts`:**
```ts
import type { Card } from './card'

export interface Board {
  id: string
  name: string
  icon: string
  position: number
  cards: Card[]
}

export interface LibraryItem { key: string; label: string; icon: string; desc: string }
export interface LibraryGroup { group: string; items: LibraryItem[] }

export interface ReorderItem { id: string; position: number }

export interface Prefs {
  theme: 'calm' | 'precise' | 'soft'
  accent: string
  density: 'comfortable' | 'compact'
  chat_side: 'right' | 'left'
  rail_open: boolean
  chat_open: boolean
  dotgrid: boolean
}
export type PrefsUpdate = Partial<Prefs>
```

- [ ] **Step 5: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/lib/api.test.ts`
Expected: PASS (4 tests).

- [ ] **Step 6: Commit**
```bash
git add ct_ui/src/types/board.ts ct_ui/src/lib/api.ts ct_ui/src/lib/api.test.ts
git commit -m "feat(ct_ui): api client + board/prefs/library types"
```

---

## Task 2: atlasApi endpoint module

**Files:** create `ct_ui/src/api/atlas.ts`, `ct_ui/src/api/atlas.test.ts`.

- [ ] **Step 1: Write the failing test** — `ct_ui/src/api/atlas.test.ts`:
```ts
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { atlasApi } from './atlas'
import { apiClient } from '../lib/api'

beforeEach(() => vi.restoreAllMocks())

describe('atlasApi', () => {
  it('listBoards GETs /boards', async () => {
    const spy = vi.spyOn(apiClient, 'get').mockResolvedValue([])
    await atlasApi.listBoards()
    expect(spy).toHaveBeenCalledWith('/boards')
  })
  it('addCard POSTs the key to the board cards path', async () => {
    const spy = vi.spyOn(apiClient, 'post').mockResolvedValue({})
    await atlasApi.addCard('b1', 'otd')
    expect(spy).toHaveBeenCalledWith('/boards/b1/cards', { key: 'otd' })
  })
  it('reorderCards PATCHes the board cards path with the order array', async () => {
    const spy = vi.spyOn(apiClient, 'patch').mockResolvedValue([])
    await atlasApi.reorderCards('b1', [{ id: 'c1', position: 0 }])
    expect(spy).toHaveBeenCalledWith('/boards/b1/cards', [{ id: 'c1', position: 0 }])
  })
  it('refreshCard PATCHes /cards/:id with refresh:true', async () => {
    const spy = vi.spyOn(apiClient, 'patch').mockResolvedValue({})
    await atlasApi.refreshCard('c1')
    expect(spy).toHaveBeenCalledWith('/cards/c1', { refresh: true })
  })
  it('duplicateCard POSTs /cards/:id/duplicate', async () => {
    const spy = vi.spyOn(apiClient, 'post').mockResolvedValue({})
    await atlasApi.duplicateCard('c1')
    expect(spy).toHaveBeenCalledWith('/cards/c1/duplicate')
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/api/atlas.test.ts`
Expected: FAIL — cannot resolve `./atlas`.

- [ ] **Step 3: Implement `ct_ui/src/api/atlas.ts`:**
```ts
import { apiClient } from '../lib/api'
import type { Card } from '../types/card'
import type { Board, LibraryGroup, Prefs, PrefsUpdate, ReorderItem } from '../types/board'

export const atlasApi = {
  // boards
  listBoards: () => apiClient.get<Board[]>('/boards'),
  createBoard: (name: string, icon = 'grid') => apiClient.post<Board>('/boards', { name, icon }),
  // library
  getLibrary: () => apiClient.get<LibraryGroup[]>('/library'),
  // cards
  addCard: (boardId: string, key: string) => apiClient.post<Card>(`/boards/${boardId}/cards`, { key }),
  reorderCards: (boardId: string, items: ReorderItem[]) => apiClient.patch<Card[]>(`/boards/${boardId}/cards`, items),
  refreshCard: (cardId: string) => apiClient.patch<Card>(`/cards/${cardId}`, { refresh: true }),
  duplicateCard: (cardId: string) => apiClient.post<Card>(`/cards/${cardId}/duplicate`),
  removeCard: (cardId: string) => apiClient.delete(`/cards/${cardId}`),
  // prefs
  getPrefs: () => apiClient.get<Prefs>('/prefs'),
  updatePrefs: (patch: PrefsUpdate) => apiClient.patch<Prefs>('/prefs', patch),
}
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/api/atlas.test.ts`
Expected: PASS (5 tests).

- [ ] **Step 5: Commit**
```bash
git add ct_ui/src/api/atlas.ts ct_ui/src/api/atlas.test.ts
git commit -m "feat(ct_ui): atlasApi endpoint module"
```

---

## Task 3: Test query wrapper + board/card hooks

**Files:** create `ct_ui/src/test/queryWrapper.tsx`, `ct_ui/src/hooks/useBoards.ts`, `ct_ui/src/hooks/useBoards.test.tsx`.

- [ ] **Step 1: Create the test util** — `ct_ui/src/test/queryWrapper.tsx`:
```tsx
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import type { ReactElement, ReactNode } from 'react'

export function makeClient() {
  return new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
}

export function renderWithClient(ui: ReactElement, client = makeClient()) {
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  return { client, ...render(ui, { wrapper }) }
}
```

- [ ] **Step 2: Write the failing test** — `ct_ui/src/hooks/useBoards.test.tsx`:
```tsx
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { renderHook, waitFor, act } from '@testing-library/react'
import { QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { makeClient } from '../test/queryWrapper'
import { useBoards, useAddCard, useReorderCards } from './useBoards'
import { atlasApi } from '../api/atlas'

function wrapper(client = makeClient()) {
  return ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

beforeEach(() => vi.restoreAllMocks())

describe('useBoards', () => {
  it('loads boards', async () => {
    vi.spyOn(atlasApi, 'listBoards').mockResolvedValue([{ id: 'b1', name: 'Ops', icon: 'home', position: 0, cards: [] }])
    const { result } = renderHook(() => useBoards(), { wrapper: wrapper() })
    await waitFor(() => expect(result.current.data?.[0].name).toBe('Ops'))
  })
})

describe('useAddCard', () => {
  it('calls atlasApi.addCard and invalidates boards', async () => {
    const add = vi.spyOn(atlasApi, 'addCard').mockResolvedValue({ id: 'c1' } as never)
    const client = makeClient()
    const invalidate = vi.spyOn(client, 'invalidateQueries')
    const { result } = renderHook(() => useAddCard(), { wrapper: wrapper(client) })
    await act(async () => { await result.current.mutateAsync({ boardId: 'b1', key: 'otd' }) })
    expect(add).toHaveBeenCalledWith('b1', 'otd')
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['boards'] })
  })
})

describe('useReorderCards', () => {
  it('calls atlasApi.reorderCards with the order array', async () => {
    const reorder = vi.spyOn(atlasApi, 'reorderCards').mockResolvedValue([])
    const { result } = renderHook(() => useReorderCards(), { wrapper: wrapper() })
    await act(async () => { await result.current.mutateAsync({ boardId: 'b1', items: [{ id: 'c1', position: 0 }] }) })
    expect(reorder).toHaveBeenCalledWith('b1', [{ id: 'c1', position: 0 }])
  })
})
```

- [ ] **Step 3: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/hooks/useBoards.test.tsx`
Expected: FAIL — cannot resolve `./useBoards`.

- [ ] **Step 4: Implement `ct_ui/src/hooks/useBoards.ts`:**
```ts
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { atlasApi } from '../api/atlas'
import type { ReorderItem } from '../types/board'

const BOARDS = 'boards'
const LIBRARY = 'library'

export function useBoards() {
  return useQuery({ queryKey: [BOARDS], queryFn: () => atlasApi.listBoards() })
}

export function useLibrary() {
  return useQuery({ queryKey: [LIBRARY], queryFn: () => atlasApi.getLibrary() })
}

function useBoardsMutation<V>(fn: (vars: V) => Promise<unknown>) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: fn,
    onSuccess: () => { qc.invalidateQueries({ queryKey: [BOARDS] }) },
  })
}

export const useCreateBoard = () => useBoardsMutation((name: string) => atlasApi.createBoard(name))
export const useAddCard = () => useBoardsMutation(({ boardId, key }: { boardId: string; key: string }) => atlasApi.addCard(boardId, key))
export const useRemoveCard = () => useBoardsMutation((cardId: string) => atlasApi.removeCard(cardId))
export const useDuplicateCard = () => useBoardsMutation((cardId: string) => atlasApi.duplicateCard(cardId))
export const useRefreshCard = () => useBoardsMutation((cardId: string) => atlasApi.refreshCard(cardId))
export const useReorderCards = () => useBoardsMutation(({ boardId, items }: { boardId: string; items: ReorderItem[] }) => atlasApi.reorderCards(boardId, items))
```

- [ ] **Step 5: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/hooks/useBoards.test.tsx`
Expected: PASS (3 tests).

- [ ] **Step 6: Commit**
```bash
git add ct_ui/src/test/queryWrapper.tsx ct_ui/src/hooks/useBoards.ts ct_ui/src/hooks/useBoards.test.tsx
git commit -m "feat(ct_ui): board/card query+mutation hooks + test query wrapper"
```

---

## Task 4: Prefs hook

**Files:** create `ct_ui/src/hooks/usePrefs.ts`, `ct_ui/src/hooks/usePrefs.test.tsx`.

- [ ] **Step 1: Write the failing test** — `ct_ui/src/hooks/usePrefs.test.tsx`:
```tsx
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { renderHook, waitFor, act } from '@testing-library/react'
import { QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { makeClient } from '../test/queryWrapper'
import { usePrefs, useUpdatePrefs } from './usePrefs'
import { atlasApi } from '../api/atlas'
import type { Prefs } from '../types/board'

const PREFS: Prefs = { theme: 'calm', accent: 'oklch(0.58 0.15 252)', density: 'comfortable', chat_side: 'right', rail_open: true, chat_open: true, dotgrid: false }
function wrapper(client = makeClient()) {
  return ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>
}
beforeEach(() => vi.restoreAllMocks())

describe('usePrefs', () => {
  it('loads prefs', async () => {
    vi.spyOn(atlasApi, 'getPrefs').mockResolvedValue(PREFS)
    const { result } = renderHook(() => usePrefs(), { wrapper: wrapper() })
    await waitFor(() => expect(result.current.data?.theme).toBe('calm'))
  })
  it('useUpdatePrefs patches and invalidates', async () => {
    const upd = vi.spyOn(atlasApi, 'updatePrefs').mockResolvedValue({ ...PREFS, theme: 'precise' })
    const client = makeClient()
    const invalidate = vi.spyOn(client, 'invalidateQueries')
    const { result } = renderHook(() => useUpdatePrefs(), { wrapper: wrapper(client) })
    await act(async () => { await result.current.mutateAsync({ theme: 'precise' }) })
    expect(upd).toHaveBeenCalledWith({ theme: 'precise' })
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['prefs'] })
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/hooks/usePrefs.test.tsx`
Expected: FAIL — cannot resolve `./usePrefs`.

- [ ] **Step 3: Implement `ct_ui/src/hooks/usePrefs.ts`:**
```ts
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { atlasApi } from '../api/atlas'
import type { PrefsUpdate } from '../types/board'

const PREFS = 'prefs'

export function usePrefs() {
  return useQuery({ queryKey: [PREFS], queryFn: () => atlasApi.getPrefs() })
}

export function useUpdatePrefs() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (patch: PrefsUpdate) => atlasApi.updatePrefs(patch),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [PREFS] }) },
  })
}
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/hooks/usePrefs.test.tsx`
Expected: PASS (2 tests).

- [ ] **Step 5: Commit**
```bash
git add ct_ui/src/hooks/usePrefs.ts ct_ui/src/hooks/usePrefs.test.tsx
git commit -m "feat(ct_ui): prefs query+update hook"
```

---

## Task 5: reorder helper

**Files:** create `ct_ui/src/lib/reorder.ts`, `ct_ui/src/lib/reorder.test.ts`.

- [ ] **Step 1: Write the failing test** — `ct_ui/src/lib/reorder.test.ts`:
```ts
import { describe, it, expect } from 'vitest'
import { reorderCards } from './reorder'
import type { Card } from '../types/card'

function cards(...ids: string[]): Card[] {
  return ids.map((id, i) => ({ id, key: 'k', type: 'kpi', title: id, span: 1, position: i, data: {} as never }))
}

describe('reorderCards', () => {
  it('moves the active card before the over card and re-densifies positions', () => {
    const out = reorderCards(cards('a', 'b', 'c', 'd'), 'd', 'b')
    expect(out.map((c) => c.id)).toEqual(['a', 'd', 'b', 'c'])
    expect(out.map((c) => c.position)).toEqual([0, 1, 2, 3])
  })
  it('moving onto itself is a no-op', () => {
    const out = reorderCards(cards('a', 'b', 'c'), 'b', 'b')
    expect(out.map((c) => c.id)).toEqual(['a', 'b', 'c'])
  })
  it('returns the original list when an id is unknown', () => {
    const list = cards('a', 'b')
    expect(reorderCards(list, 'z', 'a')).toBe(list)
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/lib/reorder.test.ts`
Expected: FAIL — cannot resolve `./reorder`.

- [ ] **Step 3: Implement `ct_ui/src/lib/reorder.ts`:**
```ts
import { arrayMove } from '@dnd-kit/sortable'
import type { Card } from '../types/card'

/** Move `activeId` to `overId`'s slot, returning a new array with dense 0..n-1 positions. */
export function reorderCards(cards: Card[], activeId: string, overId: string): Card[] {
  if (activeId === overId) return cards
  const from = cards.findIndex((c) => c.id === activeId)
  const to = cards.findIndex((c) => c.id === overId)
  if (from === -1 || to === -1) return cards
  return arrayMove(cards, from, to).map((c, i) => ({ ...c, position: i }))
}
```

- [ ] **Step 4: Install dnd-kit** (needed for the import to resolve):

Run: `cd ct_ui && npm install @dnd-kit/core@^6.1.0 @dnd-kit/sortable@^8.0.0 @dnd-kit/utilities@^3.2.2`
Expected: installs, updates package.json + lock.

- [ ] **Step 5: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/lib/reorder.test.ts`
Expected: PASS (3 tests).

- [ ] **Step 6: Commit**
```bash
git add ct_ui/src/lib/reorder.ts ct_ui/src/lib/reorder.test.ts ct_ui/package.json ct_ui/package-lock.json
git commit -m "feat(ct_ui): dnd-kit + reorderCards helper"
```

---

## Task 6: AddCardMenu

**Files:** create `ct_ui/src/components/board/AddCardMenu.tsx`, `ct_ui/src/components/board/board.css`, `ct_ui/src/components/board/AddCardMenu.test.tsx`; modify `ct_ui/src/index.css`.

- [ ] **Step 1: Create `ct_ui/src/components/board/board.css`** (ported from the prototype's components.css `.board-*` + `.lib-*` + responsive; `.lib-pop` itself is already in ui.css from Plan 2, so only the lib search/list/item rules + board layout go here):
```css
/* ---------- board ---------- */
.board-wrap { flex: 1; display: flex; flex-direction: column; min-width: 0; }
.board-toolbar {
  flex: none; display: flex; align-items: center; justify-content: space-between; gap: 14px;
  padding: 14px 22px; border-bottom: 1px solid var(--border); background: var(--surface);
}
.board-scroll { flex: 1; overflow-y: auto; padding: 22px; }
.app-shell[data-dotgrid="true"] .board-scroll {
  background-image: radial-gradient(var(--border-strong) 1px, transparent 1px);
  background-size: 22px 22px;
}
.board-grid {
  display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: var(--board-gap); align-items: stretch;
  max-width: 1500px; margin: 0 auto;
}
.board-empty {
  display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center;
  min-height: 60vh; animation: fade-in .3s ease;
}
/* ---------- add-card library ---------- */
.lib-search { display: flex; align-items: center; gap: 8px; padding: 8px 10px; border: 1px solid var(--border-strong); border-radius: var(--radius-sm); background: var(--surface-2); }
.lib-search input { flex: 1; border: none; background: transparent; outline: none; font-family: inherit; font-size: 13px; color: var(--text); }
.lib-list { max-height: 360px; overflow-y: auto; padding: 0 5px 8px; }
.lib-item { display: flex; align-items: center; gap: 10px; width: 100%; padding: 8px 7px; border: none; background: transparent; border-radius: var(--radius-sm); transition: background .12s; }
.lib-item:hover { background: var(--gray-100); }
.lib-item:hover svg:last-child { color: var(--accent); }

/* Target the direct grid child (the SortableCard wrapper, not the nested
   .opcard) so the responsive span override actually applies. */
@media (max-width: 1180px) {
  .board-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .board-grid > * { grid-column: span 2 !important; }
}
@media (max-width: 720px) {
  .board-grid { grid-template-columns: 1fr; }
  .board-grid > * { grid-column: span 1 !important; }
}
```

- [ ] **Step 2: Add to `ct_ui/src/index.css`** (after the cards.css import):
```css
@import './components/board/board.css';
```

- [ ] **Step 3: Write the failing test** — `ct_ui/src/components/board/AddCardMenu.test.tsx`:
```tsx
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AddCardMenu } from './AddCardMenu'
import type { LibraryGroup } from '../../types/board'

const LIB: LibraryGroup[] = [
  { group: 'Summary stats', items: [
    { key: 'otd', label: 'On-time delivery', icon: 'truck', desc: 'KPI · delivery' },
    { key: 'fillrate', label: 'Order fill rate', icon: 'box', desc: 'KPI · fulfillment' },
  ] },
  { group: 'Charts', items: [{ key: 'revtrend', label: 'Revenue trend', icon: 'line', desc: 'Line · 12mo' }] },
]

describe('AddCardMenu', () => {
  it('renders grouped library items', () => {
    render(<AddCardMenu library={LIB} onAdd={vi.fn()} onClose={vi.fn()} />)
    expect(screen.getByText('Summary stats')).toBeInTheDocument()
    expect(screen.getByText('On-time delivery')).toBeInTheDocument()
    expect(screen.getByText('Revenue trend')).toBeInTheDocument()
  })
  it('filters by the search query (label or desc)', async () => {
    render(<AddCardMenu library={LIB} onAdd={vi.fn()} onClose={vi.fn()} />)
    await userEvent.type(screen.getByPlaceholderText('Search cards…'), 'fill')
    expect(screen.getByText('Order fill rate')).toBeInTheDocument()
    expect(screen.queryByText('Revenue trend')).not.toBeInTheDocument()
  })
  it('calls onAdd(key) then onClose when an item is clicked', async () => {
    const onAdd = vi.fn(), onClose = vi.fn()
    render(<AddCardMenu library={LIB} onAdd={onAdd} onClose={onClose} />)
    await userEvent.click(screen.getByText('On-time delivery'))
    expect(onAdd).toHaveBeenCalledWith('otd')
    expect(onClose).toHaveBeenCalled()
  })
  it('closes on outside click', () => {
    const onClose = vi.fn()
    render(<div><button data-testid="out">x</button><AddCardMenu library={LIB} onAdd={vi.fn()} onClose={onClose} /></div>)
    fireEvent.mouseDown(screen.getByTestId('out'))
    expect(onClose).toHaveBeenCalled()
  })
})
```

- [ ] **Step 4: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/board/AddCardMenu.test.tsx`
Expected: FAIL — cannot resolve `./AddCardMenu`.

- [ ] **Step 5: Implement `ct_ui/src/components/board/AddCardMenu.tsx`** (reuses the Plan 2 `Popover` for outside-click/escape; `.lib-pop` positioning from ui.css):
```tsx
import { useState, type RefObject } from 'react'
import { Popover } from '../ui/Popover'
import { Icon, type IconName } from '../ui/Icon'
import type { LibraryGroup } from '../../types/board'

export function AddCardMenu({ library, onAdd, onClose, triggerRef }: {
  library: LibraryGroup[]
  onAdd: (key: string) => void
  onClose: () => void
  triggerRef?: RefObject<HTMLElement | null>
}) {
  const [q, setQ] = useState('')
  const ql = q.toLowerCase()
  return (
    <Popover onClose={onClose} triggerRef={triggerRef} role="dialog" className="lib-pop">
      <div style={{ padding: '12px 12px 8px' }}>
        <div style={{ fontSize: 13.5, fontWeight: 700, marginBottom: 2 }}>Add a card</div>
        <div style={{ fontSize: 11.5, color: 'var(--text-faint)', marginBottom: 10 }}>Pick from the library — or just ask the assistant.</div>
        <div className="lib-search">
          <Icon name="search" size={14} style={{ color: 'var(--text-faint)' }} />
          <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search cards…" />
        </div>
      </div>
      <div className="lib-list scroll">
        {library.map((group) => {
          const items = group.items.filter((it) => !ql || it.label.toLowerCase().includes(ql) || it.desc.toLowerCase().includes(ql))
          if (!items.length) return null
          return (
            <div key={group.group} style={{ marginBottom: 8 }}>
              <div className="eyebrow" style={{ fontSize: 10, color: 'var(--text-faint)', padding: '4px 12px' }}>{group.group}</div>
              {items.map((it) => (
                <button key={it.key} type="button" className="lib-item" onClick={() => { onAdd(it.key); onClose() }}>
                  <span style={{ width: 30, height: 30, borderRadius: 8, background: 'var(--gray-100)', color: 'var(--text-soft)', display: 'grid', placeItems: 'center', flex: 'none' }}>
                    <Icon name={it.icon as IconName} size={15} />
                  </span>
                  <div style={{ minWidth: 0, textAlign: 'left', flex: 1 }}>
                    <div style={{ fontSize: 13, fontWeight: 500 }}>{it.label}</div>
                    <div style={{ fontSize: 11, color: 'var(--text-faint)' }}>{it.desc}</div>
                  </div>
                  <Icon name="plus" size={15} style={{ color: 'var(--text-faint)', flex: 'none' }} />
                </button>
              ))}
            </div>
          )
        })}
      </div>
    </Popover>
  )
}
```

- [ ] **Step 6: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/board/AddCardMenu.test.tsx`
Expected: PASS (4 tests).

- [ ] **Step 7: Commit**
```bash
git add ct_ui/src/components/board/AddCardMenu.tsx ct_ui/src/components/board/board.css ct_ui/src/components/board/AddCardMenu.test.tsx ct_ui/src/index.css
git commit -m "feat(ct_ui): AddCardMenu library popover + board styles"
```

---

## Task 7: ExpandModal

**Files:** create `ct_ui/src/components/board/ExpandModal.tsx`, `ct_ui/src/components/board/ExpandModal.test.tsx`.

- [ ] **Step 1: Write the failing test** — `ct_ui/src/components/board/ExpandModal.test.tsx`:
```tsx
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { ExpandModal } from './ExpandModal'
import type { Card } from '../../types/card'

const CARD: Card = {
  id: 'k1', key: 'otd', type: 'kpi', title: 'On-time delivery', subtitle: 'last 14d', span: 1, position: 0,
  data: { value: '94.2', unit: '%', delta: 1.8, deltaLabel: 'vs last wk', spark: [1, 2, 3], good: 'up', foot: '12,840 shipments' },
}

describe('ExpandModal', () => {
  it('renders the card title + body at fullscreen and closes on Escape', () => {
    const onClose = vi.fn()
    render(<ExpandModal card={CARD} onClose={onClose} />)
    expect(screen.getByRole('dialog')).toHaveAccessibleName('On-time delivery')
    expect(screen.getByText('94.2')).toBeInTheDocument()
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(onClose).toHaveBeenCalledOnce()
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/board/ExpandModal.test.tsx`
Expected: FAIL — cannot resolve `./ExpandModal`.

- [ ] **Step 3: Implement `ct_ui/src/components/board/ExpandModal.tsx`** (reuses the Plan 2 `Modal` + Plan 3 `CardBody`; KPI scaled 1.1× per design `07`):
```tsx
import { Modal } from '../ui/Modal'
import { CardBody } from '../cards/CardBody'
import type { Card } from '../../types/card'

export function ExpandModal({ card, onClose }: { card: Card; onClose: () => void }) {
  return (
    <Modal open onClose={onClose} title={card.title} subtitle={card.subtitle ?? undefined}>
      <div style={{ transform: card.type === 'kpi' ? 'scale(1.1)' : 'none', transformOrigin: 'top left' }}>
        <CardBody card={card} />
      </div>
    </Modal>
  )
}
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/board/ExpandModal.test.tsx`
Expected: PASS (1 test).

- [ ] **Step 5: Commit**
```bash
git add ct_ui/src/components/board/ExpandModal.tsx ct_ui/src/components/board/ExpandModal.test.tsx
git commit -m "feat(ct_ui): ExpandModal fullscreen card view"
```

---

## Task 8: SortableCard (dnd-kit adapter)

**Files:** create `ct_ui/src/components/board/SortableCard.tsx`, `ct_ui/src/components/board/SortableCard.test.tsx`.

`SortableCard` wraps `CardShell` with `useSortable`, feeding dnd-kit's `listeners` into `dragHandleProps` (NOT `attributes`, which carry a conflicting `role="button"` for our native-button handle) and applying the sortable transform.

- [ ] **Step 1: Write the failing test** — `ct_ui/src/components/board/SortableCard.test.tsx`:
```tsx
import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { DndContext } from '@dnd-kit/core'
import { SortableContext } from '@dnd-kit/sortable'
import { SortableCard } from './SortableCard'
import type { Card } from '../../types/card'

const CARD: Card = {
  id: 'k1', key: 'otd', type: 'kpi', title: 'On-time delivery', span: 1, position: 0,
  data: { value: '94.2', unit: '%', delta: 1, deltaLabel: 'x', spark: [1, 2], good: 'up', foot: 'f' },
}

function noop() {}

describe('SortableCard', () => {
  it('renders the CardShell with a working drag handle inside dnd context', () => {
    render(
      <DndContext>
        <SortableContext items={['k1']}>
          <SortableCard card={CARD} onExpand={noop} onDuplicate={noop} onRemove={noop} onRefresh={noop} />
        </SortableContext>
      </DndContext>
    )
    expect(screen.getByRole('heading', { name: 'On-time delivery' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Drag to reorder' })).toBeInTheDocument()
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/board/SortableCard.test.tsx`
Expected: FAIL — cannot resolve `./SortableCard`.

- [ ] **Step 3: Implement `ct_ui/src/components/board/SortableCard.tsx`:**
```tsx
import { useSortable } from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import { CardShell } from '../cards/CardShell'
import type { Card } from '../../types/card'

export function SortableCard({ card, aiBadge, onExpand, onDuplicate, onRemove, onRefresh }: {
  card: Card
  aiBadge?: boolean
  onExpand: () => void
  onDuplicate: () => void
  onRemove: () => void
  onRefresh?: () => void
}) {
  const { setNodeRef, listeners, transform, transition, isDragging, isOver } = useSortable({ id: card.id })
  // dnd-kit `listeners` are pointer/keyboard handlers; we deliberately do NOT spread
  // `attributes` (its role="button"/tabIndex clash with our native <button> handle).
  return (
    <div ref={setNodeRef} style={{ transform: CSS.Transform.toString(transform), transition, gridColumn: `span ${card.span}` }}>
      <CardShell
        card={card} aiBadge={aiBadge} isDragging={isDragging} isDragOver={isOver}
        dragHandleProps={listeners}
        onExpand={onExpand} onDuplicate={onDuplicate} onRemove={onRemove} onRefresh={onRefresh}
      />
    </div>
  )
}
```

> Note: the wrapping `<div>` carries `gridColumn` so the sortable node (not the inner `.opcard`) owns the grid placement; `CardShell`'s own `gridColumn` style then applies to its root inside, which is harmless (the outer wins for layout). The `dragHandleProps` type is `HTMLAttributes<HTMLButtonElement>`; dnd-kit's listener map is structurally compatible (event handlers) — if TS complains, cast `listeners as HTMLAttributes<HTMLButtonElement>`.

- [ ] **Step 4: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/board/SortableCard.test.tsx`
Expected: PASS (1 test).

- [ ] **Step 5: Commit**
```bash
git add ct_ui/src/components/board/SortableCard.tsx ct_ui/src/components/board/SortableCard.test.tsx
git commit -m "feat(ct_ui): SortableCard dnd-kit adapter for CardShell"
```

---

## Task 9: Board component

**Files:** create `ct_ui/src/components/board/Board.tsx`, `ct_ui/src/components/board/Board.test.tsx`.

The `Board` owns the toolbar (title + Add card), the dnd `DndContext`/`SortableContext` grid of `SortableCard`s, the empty state, and the `ExpandModal`. It takes the board + the mutation callbacks as props (the host wires the hooks), keeping `Board` testable without a live API.

- [ ] **Step 1: Write the failing test** — `ct_ui/src/components/board/Board.test.tsx`:
```tsx
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Board } from './Board'
import { useToastStore } from '../../store/toast'
import type { Board as BoardT } from '../../types/board'

const BOARD: BoardT = {
  id: 'b1', name: 'Daily operations', icon: 'home', position: 0,
  cards: [
    { id: 'k1', key: 'otd', type: 'kpi', title: 'On-time delivery', span: 1, position: 0,
      data: { value: '94.2', unit: '%', delta: 1, deltaLabel: 'x', spark: [1, 2], good: 'up', foot: 'f' } },
  ],
}
const LIB = [{ group: 'Summary stats', items: [{ key: 'fillrate', label: 'Order fill rate', icon: 'box', desc: 'KPI' }] }]

function actions() {
  return { onAddCard: vi.fn(), onRemoveCard: vi.fn(), onDuplicateCard: vi.fn(), onRefreshCard: vi.fn(), onReorder: vi.fn() }
}
beforeEach(() => useToastStore.setState({ toasts: [] }))

describe('Board', () => {
  it('renders the toolbar title, card count, and the cards', () => {
    render(<Board board={BOARD} library={LIB} {...actions()} />)
    expect(screen.getByRole('heading', { name: 'Daily operations' })).toBeInTheDocument()
    expect(screen.getByText(/1 card/)).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'On-time delivery' })).toBeInTheDocument()
  })
  it('opens AddCardMenu and adds a card', async () => {
    const a = actions()
    render(<Board board={BOARD} library={LIB} {...a} />)
    await userEvent.click(screen.getByRole('button', { name: /Add card/ }))
    await userEvent.click(screen.getByText('Order fill rate'))
    expect(a.onAddCard).toHaveBeenCalledWith('fillrate')
  })
  it('fires onRemoveCard from a card menu', async () => {
    const a = actions()
    render(<Board board={BOARD} library={LIB} {...a} />)
    await userEvent.click(screen.getByRole('button', { name: 'Card options' }))
    await userEvent.click(screen.getByRole('button', { name: /Remove/ }))
    expect(a.onRemoveCard).toHaveBeenCalledWith('k1')
  })
  it('shows the empty state for a board with no cards', () => {
    render(<Board board={{ ...BOARD, cards: [] }} library={LIB} {...actions()} />)
    expect(screen.getByText('This board is empty')).toBeInTheDocument()
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/board/Board.test.tsx`
Expected: FAIL — cannot resolve `./Board`.

- [ ] **Step 3: Implement `ct_ui/src/components/board/Board.tsx`:**
```tsx
import { useRef, useState } from 'react'
import { DndContext, PointerSensor, KeyboardSensor, useSensor, useSensors, closestCenter, type DragEndEvent } from '@dnd-kit/core'
import { SortableContext, sortableKeyboardCoordinates, rectSortingStrategy } from '@dnd-kit/sortable'
import { Button } from '../ui/Button'
import { Icon } from '../ui/Icon'
import { SortableCard } from './SortableCard'
import { AddCardMenu } from './AddCardMenu'
import { ExpandModal } from './ExpandModal'
import { reorderCards } from '../../lib/reorder'
import { useToastStore } from '../../store/toast'
import type { Board as BoardT, LibraryGroup } from '../../types/board'
import type { Card } from '../../types/card'

export function Board({
  board, library, justAddedId, onAddCard, onRemoveCard, onDuplicateCard, onRefreshCard, onReorder,
}: {
  board: BoardT
  library: LibraryGroup[]
  justAddedId?: string | null
  onAddCard: (key: string) => void
  onRemoveCard: (cardId: string) => void
  onDuplicateCard: (cardId: string) => void
  onRefreshCard: (cardId: string) => void
  onReorder: (items: { id: string; position: number }[]) => void
}) {
  const [addOpen, setAddOpen] = useState(false)
  const [expand, setExpand] = useState<Card | null>(null)
  const addAnchor = useRef<HTMLDivElement>(null)
  const push = useToastStore((s) => s.push)
  const cards = board.cards

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  )

  const onDragEnd = (e: DragEndEvent) => {
    const { active, over } = e
    if (!over || active.id === over.id) return
    const next = reorderCards(cards, String(active.id), String(over.id))
    // No optimistic update yet (deferred): the boards query refetches after the
    // PATCH, so the grid may briefly snap back before showing the new order.
    onReorder(next.map((c) => ({ id: c.id, position: c.position })))
  }

  const add = (key: string) => { onAddCard(key); push('Card added', 'ok') }
  const remove = (id: string) => { onRemoveCard(id); push('Card removed', 'neutral') }
  const duplicate = (id: string) => { onDuplicateCard(id); push('Card duplicated', 'ok') }
  const refresh = (id: string) => { onRefreshCard(id); push('Refreshed just now', 'ok') }

  return (
    <div className="board-wrap">
      <div className="board-toolbar">
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0 }}>
          <span style={{ width: 30, height: 30, borderRadius: 9, background: 'var(--accent-soft)', color: 'var(--accent)', display: 'grid', placeItems: 'center', flex: 'none' }}>
            <Icon name={board.icon as never} size={16} />
          </span>
          <div style={{ minWidth: 0 }}>
            <h1 style={{ margin: 0, fontSize: 17, fontWeight: 700, letterSpacing: '-0.015em', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{board.name}</h1>
            <div style={{ fontSize: 11.5, color: 'var(--text-faint)' }}>{cards.length} card{cards.length !== 1 ? 's' : ''} · updated just now</div>
          </div>
        </div>
        <div ref={addAnchor} style={{ position: 'relative' }}>
          <Button size="sm" onClick={() => setAddOpen((o) => !o)}><Icon name="plus" size={15} stroke={2.2} />Add card</Button>
          {addOpen && <AddCardMenu library={library} triggerRef={addAnchor} onAdd={add} onClose={() => setAddOpen(false)} />}
        </div>
      </div>

      <div className="board-scroll scroll">
        {cards.length === 0 ? (
          <div className="board-empty">
            <div style={{ width: 54, height: 54, borderRadius: 15, background: 'var(--accent-softer)', color: 'var(--accent)', display: 'grid', placeItems: 'center' }}>
              <Icon name="grid" size={26} stroke={1.6} />
            </div>
            <div style={{ fontWeight: 700, fontSize: 15, marginTop: 14 }}>This board is empty</div>
            <p style={{ fontSize: 13, color: 'var(--text-soft)', maxWidth: 300, lineHeight: 1.5, margin: '6px 0 16px' }}>
              Add a card from the library, or ask the assistant to build one for you in plain language.
            </p>
            <Button onClick={() => setAddOpen(true)}><Icon name="plus" size={16} />Add your first card</Button>
          </div>
        ) : (
          <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
            <SortableContext items={cards.map((c) => c.id)} strategy={rectSortingStrategy}>
              <div className="board-grid">
                {cards.map((c) => (
                  <SortableCard
                    key={c.id} card={c} aiBadge={c.id === justAddedId}
                    onExpand={() => setExpand(c)}
                    onDuplicate={() => duplicate(c.id)}
                    onRemove={() => remove(c.id)}
                    onRefresh={() => refresh(c.id)}
                  />
                ))}
              </div>
            </SortableContext>
          </DndContext>
        )}
      </div>

      {expand && <ExpandModal card={expand} onClose={() => setExpand(null)} />}
    </div>
  )
}
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/board/Board.test.tsx`
Expected: PASS (4 tests).

- [ ] **Step 5: Commit**
```bash
git add ct_ui/src/components/board/Board.tsx ct_ui/src/components/board/Board.test.tsx
git commit -m "feat(ct_ui): Board (toolbar, dnd grid, empty state, expand)"
```

---

## Task 10: App host — wire the Board to the live API

**Files:** modify `ct_ui/src/App.tsx`, `ct_ui/src/main.tsx`.

Replace the Plan 2/3 primitives gallery with a minimal host that loads boards + library via the hooks, renders the active board's `<Board>`, and wires the mutation callbacks. A temporary `<select>` switches boards (Plan 5 replaces it with the rail). Theme is applied from prefs on boot.

- [ ] **Step 1: Replace `ct_ui/src/App.tsx`:**
```tsx
import { useEffect, useState } from 'react'
import { Board } from './components/board/Board'
import { ToastHost } from './components/ui/ToastHost'
import { applyTheme } from './lib/theme'
import {
  useBoards, useLibrary, useAddCard, useRemoveCard, useDuplicateCard, useRefreshCard, useReorderCards,
} from './hooks/useBoards'
import { usePrefs } from './hooks/usePrefs'
import { useToastStore } from './store/toast'

export default function App() {
  const boardsQ = useBoards()
  const libraryQ = useLibrary()
  const prefsQ = usePrefs()
  const addCard = useAddCard()
  const removeCard = useRemoveCard()
  const duplicateCard = useDuplicateCard()
  const refreshCard = useRefreshCard()
  const reorder = useReorderCards()
  const push = useToastStore((s) => s.push)

  const [activeId, setActiveId] = useState<string | null>(null)
  const boards = boardsQ.data ?? []
  const active = boards.find((b) => b.id === activeId) ?? boards[0]

  // apply persisted theme on boot
  useEffect(() => {
    const p = prefsQ.data
    if (p) applyTheme({ theme: p.theme, accent: p.accent, density: p.density })
  }, [prefsQ.data])

  if (boardsQ.isLoading || libraryQ.isLoading) {
    return <div style={{ padding: 32, color: 'var(--text-soft)' }}>Loading…</div>
  }
  if (boardsQ.isError) {
    return <div style={{ padding: 32, color: 'var(--neg)' }}>Failed to load boards: {(boardsQ.error as Error).message}</div>
  }
  if (!active) {
    return <div style={{ padding: 32, color: 'var(--text-soft)' }}>No boards yet. Seed the backend (python -m app.seed_atlas).</div>
  }

  const mutErr = (e: unknown) => push((e as Error).message || 'Action failed', 'warn')

  return (
    <div className="app-shell" style={{ height: '100vh', display: 'flex', flexDirection: 'column' }}>
      {/* temporary board switcher — replaced by the rail in Plan 5 */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '10px 16px', borderBottom: '1px solid var(--border)' }}>
        <span className="eyebrow" style={{ fontSize: 11, color: 'var(--text-faint)' }}>Board</span>
        <select value={active.id} onChange={(e) => setActiveId(e.target.value)}
          style={{ padding: '6px 10px', borderRadius: 'var(--radius-sm)', border: '1px solid var(--border-strong)', background: 'var(--surface)', color: 'var(--text)' }}>
          {boards.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
        </select>
      </div>
      <div className="app-body" style={{ flex: 1, display: 'flex', minHeight: 0 }}>
        <main className="main-area" style={{ flex: 1, minWidth: 0, display: 'flex' }}>
          <Board
            board={active}
            library={libraryQ.data ?? []}
            onAddCard={(key) => addCard.mutate({ boardId: active.id, key }, { onError: mutErr })}
            onRemoveCard={(id) => removeCard.mutate(id, { onError: mutErr })}
            onDuplicateCard={(id) => duplicateCard.mutate(id, { onError: mutErr })}
            onRefreshCard={(id) => refreshCard.mutate(id, { onError: mutErr })}
            onReorder={(items) => reorder.mutate({ boardId: active.id, items }, { onError: mutErr })}
          />
        </main>
      </div>
      <ToastHost />
    </div>
  )
}
```

- [ ] **Step 2: Confirm `main.tsx` QueryClient base** — `ct_ui/src/main.tsx` already wraps `App` in a `QueryClientProvider` (from Plan 2). No change needed unless it's missing; if so, ensure it matches:
```tsx
const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } },
})
```
(Read main.tsx; only edit if the provider/client isn't present.)

- [ ] **Step 3: Verify build + full suite**

Run: `cd ct_ui && npm run build`
Expected: clean (App compiles against the hooks; the gallery imports are gone).

Run: `cd ct_ui && npm run test`
Expected: all pass. (App.tsx has no unit test — it's the integration host; covered by the manual smoke in Task 11.)

- [ ] **Step 4: Commit**
```bash
git add ct_ui/src/App.tsx ct_ui/src/main.tsx
git commit -m "feat(ct_ui): wire Board to the live API (board host)"
```

---

## Task 11: Integration smoke against the live backend

**Files:** none (verification only). Requires the backend running.

- [ ] **Step 1: Ensure the backend is up and seeded.**

The dev Vite server proxies `/api` → `http://localhost:8001` (the `ct-api` service). Confirm `ct-api` is running (e.g. `docker compose up -d ct-api redis` or the full stack), and that boards are seeded:
Run (from repo root, against the running API): `curl -s http://localhost:8001/api/v1/boards | head -c 200`
Expected: a JSON array of boards (3 seeded demo boards). If empty `[]`, run the seed: `cd ct_api && ./.venv/Scripts/python -m app.seed_atlas` (needs Cloud SQL creds), then re-check.

> If you cannot reach Cloud SQL locally, record that this manual step is BLOCKED on backend access and rely on the unit tests + build for this task — the hooks/api are unit-tested against mocked fetch, so the wiring is verified in isolation.

- [ ] **Step 2: Run the dev server and exercise the board.**

Run: `cd ct_ui && npm run dev` → open http://localhost:5174. Verify:
- The active board loads real cards from the backend (KPIs/charts/table render).
- **Add card:** click "Add card", pick one → it appears and persists after reload (F5).
- **Reorder:** drag a card by its handle to a new slot → order persists after reload.
- **Duplicate / Remove / Refresh:** the ⋯ menu actions work and persist (remove/duplicate) or toast (refresh).
- **Fullscreen:** ⋯ → Open fullscreen renders the card large in a modal; Escape/scrim closes.
- **Board switch:** the temporary `<select>` switches boards and each board's cards load.

Record the outcome (pass / any issues). Stop the dev server.

- [ ] **Step 3: Commit (if any incidental fixes were needed during smoke)**
```bash
git add -A
git commit -m "fix(ct_ui): board integration smoke fixes" || echo "nothing to commit"
```

---

## Task 12: Full green — tests, build, lint

**Files:** none (verification only).

- [ ] **Step 1: Full Vitest suite**

Run: `cd ct_ui && npm run test`
Expected: ALL pass. New this plan: api (4), atlas (5), useBoards (3), usePrefs (2), reorder (3), AddCardMenu (4), ExpandModal (1), SortableCard (1), Board (4) ≈ **27 new**, on top of Plan 3's 61 → ~88 total.

- [ ] **Step 2: Typecheck + build**

Run: `cd ct_ui && npm run build`
Expected: `tsc -b` + `vite build` succeed, no errors.

- [ ] **Step 3: Lint**

Run: `cd ct_ui && npm run lint`
Expected: no errors.

- [ ] **Step 4: Commit (if any incidental fixes)**
```bash
git add -A
git commit -m "chore(ct_ui): board + data layer green (tests + build + lint)" || echo "nothing to commit"
```

---

## Self-Review (completed during planning)

**Spec coverage (§4 API + `06` state/data + `07` interactions):**
- API client + endpoint module for boards/cards/library/prefs → Tasks 1, 2 ✅
- Query/mutation hooks (load boards/library/prefs; add/remove/duplicate/refresh/reorder cards; create board; update prefs) → Tasks 3, 4 ✅
- Board grid (responsive 4→2→1 col, span) + toolbar + empty state → Tasks 6 (css), 9 ✅
- Drag-reorder via dnd-kit (handle-only, dim source, accent drop indicator from CardShell flags), persisted via PATCH → Tasks 5, 8, 9 ✅
- AddCardMenu library popover (searchable, grouped) → Task 6 ✅
- ExpandModal fullscreen (KPI 1.1×) → Task 7 ✅
- Card menu actions wired to API (Open fullscreen / Duplicate / Refresh / Remove) → Task 9 (Board) + Task 10 (host mutations) ✅
- Layout persists across reload (server-backed) → Tasks 9/10 + Task 11 smoke ✅
- Theme applied from persisted prefs on boot → Task 10 ✅

**Deferred (correctly out of scope):** full app shell — top nav, left rail, command bar, board rename, Snapshot/Share (Plan 5); Settings/Tweaks prefs UI (Plan 5, hooks built here); alerts (Plan 6); chat + the assistant `_new`/AI-badge orchestration (Plan 7); optimistic updates (later refinement). The temporary `<select>` board switcher is replaced by the rail in Plan 5.

**Placeholder scan:** none — all api/hooks/components/css/tests written in full.

**Type consistency:** `Board`/`LibraryGroup`/`Prefs`/`ReorderItem` (Task 1) consumed by atlasApi (2), hooks (3,4), AddCardMenu (6), Board (9), host (10). `Card` (Plan 3) flows through reorder (5), SortableCard (8), Board (9), ExpandModal (7). `atlasApi` method names match across the api module, hooks, and their tests (`addCard`/`removeCard`/`duplicateCard`/`refreshCard`/`reorderCards`/`createBoard`/`getPrefs`/`updatePrefs`/`listBoards`/`getLibrary`). `dragHandleProps` (CardShell, Plan 3) fed by SortableCard's `listeners`. `applyTheme` (Plan 2) consumed by the host.

---

## Notes for Plan 5 (app shell + prefs)

- **Mount point:** Plan 5 replaces `App.tsx`'s temporary `<select>` + minimal layout with the full `.app-shell` (top nav + `.rail` + `.main-area` + `.chat-dock` placeholder, all 100vh). The `Board` and its wiring stay; the host just gains the shell around it.
- **Rail:** board list from `useBoards()` (name + `cards.length` count), active highlight, "New board" → `useCreateBoard()`. Board switching = `setActiveId`.
- **Settings/prefs UI:** a Settings popover (reuse `Popover`) with theme/density/accent(5 presets)/chat-side/dot-grid, each calling `useUpdatePrefs().mutate(...)` and re-applying `applyTheme`. The `data-dotgrid` attribute on `.app-shell` drives the board dot grid (CSS already ported in Task 6).
- **dnd note:** the drag handle is a native `<button>`; `SortableCard` passes only dnd-kit `listeners` (not `attributes`) as `dragHandleProps` to avoid a role clash — keep that when extending.
- **`_new`/AI badge:** Plan 7 (chat) sets `justAddedId` when the assistant lands a card; the `Board`/host already thread `justAddedId` → `SortableCard` `aiBadge`. The board store should clear it after ~2.6s.
