import { useEffect, useLayoutEffect, useMemo, useState } from 'react'
import { insightApi } from './api/insight'
import { AppShell } from './components/shell/AppShell'
import { Board } from './components/board/Board'
import { AlertsBoard } from './components/alerts/AlertsBoard'
import { AlertFeed } from './components/alerts/AlertFeed'
import { alertQuestion } from './components/alerts/AlertDetail'
import { ToastHost } from './components/ui/ToastHost'
import { ChatPanel } from './components/chat/ChatPanel'
import { ChatPage } from './components/chat/ChatPage'
import { applyTheme } from './lib/theme'
import { ALERTS_BOARD_ID, CHAT_PAGE_ID } from './lib/constants'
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
import { usePanels } from './hooks/usePanels'
import { useAssistant } from './hooks/useAssistant'
import { useAlerts } from './hooks/useAlerts'
import { useToastStore } from './store/toast'
import type { Alert } from './types/alert'

export default function App() {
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
  // Alerts and Chat are pages over the board, not in place of it: Boards goes back to the same
  // board, and the conversation about that board carries on.
  const [page, setPage] = useState<string | null>(null)
  const boards = boardsQ.data ?? []
  const found = boards.find((b) => b.id === activeId) ?? boards[0]
  const linkValues = found && found.id === link.board ? link.values : null
  const active = useMemo(
    () => (found && linkValues ? { ...found, variables: withUrlValues(found.variables, linkValues) } : found),
    [found, linkValues])
  const mutErr = (e: unknown) => push((e as Error).message || 'Action failed', 'warn')
  const { phone, prefs, setPref } = usePanels(prefsQ.data, (patch) => updatePrefs.mutate(patch, { onError: mutErr }))
  const savedPrefs = prefsQ.data
  const assistant = useAssistant(active?.id)
  const alertsQ = useAlerts()

  useEffect(() => {
    if (active) writeUrl(active.id, active.variables)
  }, [active])

  // Apply the saved density and colour, on load and on every change (useUpdatePrefs
  // writes the cache). A layout effect, so nothing is painted in the default colour first.
  useLayoutEffect(() => {
    if (savedPrefs) applyTheme(savedPrefs)
  }, [savedPrefs])

  if (boardsQ.isLoading || libraryQ.isLoading || prefsQ.isLoading) {
    return <div style={{ padding: 32, color: 'var(--text-soft)' }}>Loading…</div>
  }
  if (boardsQ.isError) {
    return <div style={{ padding: 32, color: 'var(--neg)' }}>Failed to load boards: {(boardsQ.error as Error).message}</div>
  }
  if (!prefs || !active) {
    return <div style={{ padding: 32, color: 'var(--text-soft)' }}>No boards yet. Seed the backend (python -m app.seed_atlas).</div>
  }

  // On a phone the board list sits above the page, so choosing one closes it.
  const openPage = (id: string) => {
    const overBoard = id === ALERTS_BOARD_ID || id === CHAT_PAGE_ID
    setPage(overBoard ? id : null)
    if (!overBoard) setActiveId(id)
    if (phone) setPref({ rail_open: false })
  }

  const newBoard = () => createBoard.mutate('New board', {
    onSuccess: (b) => openPage(b.id),
    onError: mutErr,
  })

  const removeBoard = (id: string) => deleteBoard.mutate(id, {
    onSuccess: () => { if (id === active.id) setActiveId(null); push('Board deleted', 'neutral') },
    onError: mutErr,
  })
  // A question about an alert is a chat of its own, on the Chat page.
  const askAbout = (alert: Alert) => {
    openPage(CHAT_PAGE_ID)
    void assistant.send(alertQuestion(alert), true)
  }
  const newGroup = () => createGroup.mutate('New group', { onError: mutErr })

  const alertsUnread = (alertsQ.data ?? []).filter((a) => a.unread).length
  const groups = groupsQ.data ?? []

  return (
    <>
      <AppShell
        boards={boards} groups={groups} activeId={page ?? active.id} prefs={prefs}
        alertsUnread={alertsUnread}
        onSelectBoard={openPage} onShowBoards={() => setPage(null)} onNewBoard={newBoard} onPrefChange={setPref}
        onNewGroup={newGroup}
        onExamplesBoard={() => examplesBoard.mutate(undefined, { onSuccess: (b) => openPage(b.id), onError: mutErr })}
        onQuestionsBoard={() => questionsBoard.mutate(undefined, { onSuccess: (b) => openPage(b.id), onError: mutErr })}
        onRenameBoard={(id, name) => renameBoard.mutate({ id, name }, { onError: mutErr })}
        onDeleteBoard={removeBoard}
        onMoveBoard={(id, groupId) => moveBoard.mutate({ id, groupId }, { onError: mutErr })}
        onRenameGroup={(id, name) => renameGroup.mutate({ id, name }, { onError: mutErr })}
        onDeleteGroup={(id) => deleteGroup.mutate(id, { onSuccess: () => push('Group deleted', 'neutral'), onError: mutErr })}
        chatPanel={(
          <ChatPanel
            messages={assistant.messages}
            busy={assistant.busy}
            loading={assistant.loading}
            boardId={active?.id}
            onSend={assistant.send}
            onStop={assistant.stop}
            onNew={assistant.newConversation}
          />
        )}
      >
        {(search) => (page === ALERTS_BOARD_ID ? (
          <AlertsBoard search={search} onAsk={askAbout} />
        ) : page === CHAT_PAGE_ID ? (
          <ChatPage
            board={active} boards={boards}
            messages={assistant.messages} busy={assistant.busy} loading={assistant.loading} sessionId={assistant.sessionId}
            onSend={assistant.send} onStop={assistant.stop} onNew={assistant.newConversation}
            onOpen={(chat) => {
              // a chat carries on with its own board, if that board is still there
              const boardId = boards.find((b) => b.id === chat.board_id)?.id ?? active.id
              setActiveId(boardId)
              assistant.loadSession(chat.id, boardId).catch(mutErr)
            }}
          />
        ) : (
          <Board
            board={active}
            search={search}
            feed={prefs.chat_open ? null : <AlertFeed onViewAll={() => openPage(ALERTS_BOARD_ID)} onAsk={askAbout} />}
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
        ))}
      </AppShell>
      <ToastHost />
    </>
  )
}
