import { useEffect, useMemo, useState } from 'react'
import { insightApi } from './api/insight'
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
  useBoards, useLibrary, useCreateBoard, useRenameBoard, useDeleteBoard, useMoveBoard,
  useAddCard, useRemoveCard, useDuplicateCard, useRefreshCard, useReorderCards, useResizeCard,
  useSetBoardVariables, useExamplesBoard, useQuestionsBoard,
} from './hooks/useBoards'
import { readUrl, withUrlValues, writeUrl } from './lib/boardScope'
import { useUnbindCard } from './hooks/useMetrics'
import { useUnbindReport } from './hooks/useReports'
import { useGroups, useCreateGroup, useRenameGroup, useDeleteGroup } from './hooks/useGroups'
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
  const renameBoard = useRenameBoard()
  const deleteBoard = useDeleteBoard()
  const moveBoard = useMoveBoard()
  const groupsQ = useGroups()
  const createGroup = useCreateGroup()
  const renameGroup = useRenameGroup()
  const deleteGroup = useDeleteGroup()
  const addCard = useAddCard()
  const removeCard = useRemoveCard()
  const duplicateCard = useDuplicateCard()
  const refreshCard = useRefreshCard()
  const resizeCard = useResizeCard()
  const reorder = useReorderCards()
  const unbindCard = useUnbindCard()
  const unbindReport = useUnbindReport()
  const updatePrefs = useUpdatePrefs()
  const setVariables = useSetBoardVariables()
  const examplesBoard = useExamplesBoard()
  const questionsBoard = useQuestionsBoard()
  const push = useToastStore((s) => s.push)

  // A link can name the board and carry its variable values (?board=…&bv.facility=1).
  // Those values show until the viewer changes one, which saves them to the board.
  const [link, setLink] = useState(() => readUrl())
  const [activeId, setActiveId] = useState<string | null>(link.board)
  const boards = boardsQ.data ?? []
  const found = boards.find((b) => b.id === activeId) ?? boards[0]
  const linkValues = found && found.id === link.board ? link.values : null
  const active = useMemo(
    () => (found && linkValues ? { ...found, variables: withUrlValues(found.variables, linkValues) } : found),
    [found, linkValues])
  const prefs = prefsQ.data
  const assistant = useAssistant(active?.id)
  const alertsQ = useAlerts()

  useEffect(() => {
    if (active && activeId !== ALERTS_BOARD_ID) writeUrl(active.id, active.variables)
  }, [active, activeId])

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

  const removeBoard = (id: string) => deleteBoard.mutate(id, {
    onSuccess: () => { if (id === active.id) setActiveId(null); push('Board deleted', 'neutral') },
    onError: mutErr,
  })
  const newGroup = () => createGroup.mutate('New group', { onError: mutErr })

  const onAlertsBoard = activeId === ALERTS_BOARD_ID
  const alertsUnread = (alertsQ.data ?? []).filter((a) => a.unread).length
  const groups = groupsQ.data ?? []

  return (
    <>
      <AppShell
        boards={boards} groups={groups} activeId={onAlertsBoard ? ALERTS_BOARD_ID : active.id} prefs={prefs}
        alertsUnread={alertsUnread}
        onSelectBoard={setActiveId} onNewBoard={newBoard} onPrefChange={setPref}
        onNewGroup={newGroup}
        onExamplesBoard={() => examplesBoard.mutate(undefined, { onSuccess: (b) => setActiveId(b.id), onError: mutErr })}
        onQuestionsBoard={() => questionsBoard.mutate(undefined, { onSuccess: (b) => setActiveId(b.id), onError: mutErr })}
        onRenameBoard={(id, name) => renameBoard.mutate({ id, name }, { onError: mutErr })}
        onDeleteBoard={removeBoard}
        onMoveBoard={(id, groupId) => moveBoard.mutate({ id, groupId }, { onError: mutErr })}
        onRenameGroup={(id, name) => renameGroup.mutate({ id, name }, { onError: mutErr })}
        onDeleteGroup={(id) => deleteGroup.mutate(id, { onSuccess: () => push('Group deleted', 'neutral'), onError: mutErr })}
        alertsSlot={<AlertsBell onViewBoard={() => setActiveId(ALERTS_BOARD_ID)} />}
        chatPanel={(
          <ChatPanel
            messages={assistant.messages}
            busy={assistant.busy}
            boardId={active?.id}
            onSend={assistant.send}
            onStop={assistant.stop}
            onNew={assistant.newConversation}
          />
        )}
      >
        {onAlertsBoard ? (
          <AlertsBoard />
        ) : (
          <Board
            board={active}
            justAddedId={assistant.justAddedId}
            library={libraryQ.data ?? []}
            onAddCard={(key, onAdded) => addCard.mutate({ boardId: active.id, key }, { onError: mutErr, onSuccess: onAdded })}
            onRemoveCard={(id) => removeCard.mutate(id, { onError: mutErr })}
            onDuplicateCard={(id) => duplicateCard.mutate(id, { onError: mutErr })}
            onRefreshCard={(id) => refreshCard.mutate(id, { onError: mutErr })}
            onResizeCard={(id, span) => resizeCard.mutate({ cardId: id, span }, { onError: mutErr })}
            onReorder={(items) => reorder.mutate({ boardId: active.id, items }, { onError: mutErr })}
            onUnbindCard={(id) => unbindCard.mutate(id, { onError: mutErr })}
            onUnbindReport={(id) => unbindReport.mutate(id, { onError: mutErr })}
            onOpenChat={(cardId) => {
              insightApi.openChat(cardId).then(async ({ session_id }) => {
                await assistant.loadSession(session_id)
                if (!prefs.chat_open) setPref({ chat_open: true })
              }).catch(mutErr)
            }}
            onSetVariables={(variables) => {
              setLink({ board: null, values: {} })
              setVariables.mutate({ boardId: active.id, variables }, { onError: mutErr })
            }}
          />
        )}
      </AppShell>
      <ToastHost />
    </>
  )
}
