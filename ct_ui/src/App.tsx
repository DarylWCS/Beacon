import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { AppShell } from './components/shell/AppShell'
import { Board } from './components/board/Board'
import { ToastHost } from './components/ui/ToastHost'
import { IconButton } from './components/ui/IconButton'
import { applyTheme } from './lib/theme'
import {
  useBoards, useLibrary, useCreateBoard, useAddCard, useRemoveCard, useDuplicateCard, useRefreshCard, useReorderCards,
} from './hooks/useBoards'
import { usePrefs, useUpdatePrefs } from './hooks/usePrefs'
import { useToastStore } from './store/toast'
import type { Prefs, PrefsUpdate } from './types/board'

export default function App() {
  const qc = useQueryClient()
  const boardsQ = useBoards()
  const libraryQ = useLibrary()
  const prefsQ = usePrefs()
  const createBoard = useCreateBoard()
  const addCard = useAddCard()
  const removeCard = useRemoveCard()
  const duplicateCard = useDuplicateCard()
  const refreshCard = useRefreshCard()
  const reorder = useReorderCards()
  const updatePrefs = useUpdatePrefs()
  const push = useToastStore((s) => s.push)

  const [activeId, setActiveId] = useState<string | null>(null)
  const boards = boardsQ.data ?? []
  const active = boards.find((b) => b.id === activeId) ?? boards[0]
  const prefs = prefsQ.data

  // apply persisted theme on first load
  useEffect(() => {
    if (prefs) applyTheme({ theme: prefs.theme, accent: prefs.accent, density: prefs.density })
  }, [prefs])

  if (boardsQ.isLoading || libraryQ.isLoading || prefsQ.isLoading) {
    return <div style={{ padding: 32, color: 'var(--text-soft)' }}>Loading…</div>
  }
  if (boardsQ.isError) {
    return <div style={{ padding: 32, color: 'var(--neg)' }}>Failed to load boards: {(boardsQ.error as Error).message}</div>
  }
  if (!prefs || !active) {
    return <div style={{ padding: 32, color: 'var(--text-soft)' }}>No boards yet. Seed the backend (python -m app.seed_atlas).</div>
  }

  const mutErr = (e: unknown) => push((e as Error).message || 'Action failed', 'warn')

  const setPref = (patch: PrefsUpdate) => {
    const merged: Prefs = { ...prefs, ...patch }
    qc.setQueryData(['prefs'], merged)                       // optimistic — instant UI
    if (patch.theme || patch.accent || patch.density) {
      applyTheme({ theme: merged.theme, accent: merged.accent, density: merged.density })
    }
    updatePrefs.mutate(patch, { onError: mutErr })
  }

  const newBoard = () => createBoard.mutate('New board', {
    onSuccess: (b) => setActiveId(b.id),
    onError: mutErr,
  })

  return (
    <>
      <AppShell
        boards={boards} activeId={active.id} prefs={prefs}
        onSelectBoard={setActiveId} onNewBoard={newBoard} onPrefChange={setPref}
        alertsSlot={<IconButton name="bell" label="Alerts" /> /* Plan 6 supplies AlertsBell */}
      >
        <Board
          board={active}
          library={libraryQ.data ?? []}
          onAddCard={(key) => addCard.mutate({ boardId: active.id, key }, { onError: mutErr })}
          onRemoveCard={(id) => removeCard.mutate(id, { onError: mutErr })}
          onDuplicateCard={(id) => duplicateCard.mutate(id, { onError: mutErr })}
          onRefreshCard={(id) => refreshCard.mutate(id, { onError: mutErr })}
          onReorder={(items) => reorder.mutate({ boardId: active.id, items }, { onError: mutErr })}
        />
      </AppShell>
      <ToastHost />
    </>
  )
}
