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
