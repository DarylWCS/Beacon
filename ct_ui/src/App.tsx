import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { AppShell } from './components/shell/AppShell'
import { Board } from './components/board/Board'
import { AlertsBoard } from './components/alerts/AlertsBoard'
import { ToastHost } from './components/ui/ToastHost'
import { AlertsBell } from './components/alerts/AlertsBell'
import { ChatPanel } from './components/chat/ChatPanel'
import { applyTheme } from './lib/theme'
import { ALERTS_BOARD_ID } from './lib/constants'
import {
  useBoards, useLibrary, useCreateBoard, useAddCard, useRemoveCard, useDuplicateCard, useRefreshCard, useReorderCards,
} from './hooks/useBoards'
import { usePrefs, useUpdatePrefs } from './hooks/usePrefs'
import { useAssistant } from './hooks/useAssistant'
import { useAlerts } from './hooks/useAlerts'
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
  const assistant = useAssistant(active?.id)
  const alertsQ = useAlerts()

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

  const onAlertsBoard = activeId === ALERTS_BOARD_ID
  const alertsUnread = (alertsQ.data ?? []).filter((a) => a.unread).length

  return (
    <>
      <AppShell
        boards={boards} activeId={onAlertsBoard ? ALERTS_BOARD_ID : active.id} prefs={prefs}
        alertsUnread={alertsUnread}
        onSelectBoard={setActiveId} onNewBoard={newBoard} onPrefChange={setPref}
        alertsSlot={<AlertsBell onViewBoard={() => setActiveId(ALERTS_BOARD_ID)} />}
        chatPanel={<ChatPanel messages={assistant.messages} busy={assistant.busy} onSend={assistant.send} />}
      >
        {onAlertsBoard ? (
          <AlertsBoard />
        ) : (
          <Board
            board={active}
            justAddedId={assistant.justAddedId}
            library={libraryQ.data ?? []}
            onAddCard={(key) => addCard.mutate({ boardId: active.id, key }, { onError: mutErr })}
            onRemoveCard={(id) => removeCard.mutate(id, { onError: mutErr })}
            onDuplicateCard={(id) => duplicateCard.mutate(id, { onError: mutErr })}
            onRefreshCard={(id) => refreshCard.mutate(id, { onError: mutErr })}
            onReorder={(items) => reorder.mutate({ boardId: active.id, items }, { onError: mutErr })}
          />
        )}
      </AppShell>
      <ToastHost />
    </>
  )
}
