import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { insightApi } from './api/insight'
import { AppShell } from './components/shell/AppShell'
import { Board } from './components/board/Board'
import { BoardsBar } from './components/board/BoardsBar'
import { AlertsBoard } from './components/alerts/AlertsBoard'
import { alertQuestion } from './components/alerts/ask'
import { BriefingPage } from './components/briefing/BriefingPage'
import { ToastHost } from './components/ui/ToastHost'
import { ChatPage } from './components/chat/ChatPage'
import { RulesPage } from './components/rules/RulesPage'
import { applyTheme } from './lib/theme'
import { ALERTS_BOARD_ID, BRIEFING_PAGE_ID, CHAT_PAGE_ID, RULES_PAGE_ID } from './lib/constants'
import {
  useBoards, useLibrary, useCreateBoard, useRenameBoard, useDeleteBoard, useMoveBoard,
  useAddCard, useRemoveCard, useDuplicateCard, useRefreshCard, useReorderCards, useResizeCard,
  useSetBoardVariables, useExamplesBoard, useQuestionsBoard,
} from './hooks/useBoards'
import { clearUrl, lastBoard, readUrl, rememberBoard, withUrlValues, writeUrl } from './lib/boardScope'
import { useUnbindCard } from './hooks/useMetrics'
import { useUnbindReport } from './hooks/useReports'
import { useGroups, useCreateGroup, useRenameGroup, useDeleteGroup } from './hooks/useGroups'
import { usePrefs, useUpdatePrefs } from './hooks/usePrefs'
import { useAssistant } from './hooks/useAssistant'
import { useAlerts, useMarkRead } from './hooks/useAlerts'
import { useToastStore } from './store/toast'
import type { Alert } from './types/alert'
import type { PrefsUpdate } from './types/board'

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
  const [activeId, setActiveId] = useState<string | null>(() => link.board ?? lastBoard())
  // Beacon opens on the Briefing, unless the link names a board (null).
  // The other pages are over the board, not in place of it: Boards goes back to the same
  // board, and the conversation about that board carries on.
  const [page, setPage] = useState<string | null>(link.board ? null : BRIEFING_PAGE_ID)
  // The alert the Briefing opened; the menu opens the Alerts page without one.
  const [openAlertId, setOpenAlertId] = useState<string | null>(null)
  const markRead = useMarkRead()
  const boards = boardsQ.data ?? []
  const found = boards.find((b) => b.id === activeId) ?? boards[0]
  const linkValues = found && found.id === link.board ? link.values : null
  const active = useMemo(
    () => (found && linkValues ? { ...found, variables: withUrlValues(found.variables, linkValues) } : found),
    [found, linkValues])
  const mutErr = (e: unknown) => push((e as Error).message || 'Action failed', 'warn')
  const prefs = prefsQ.data
  const setPref = (patch: PrefsUpdate) => updatePrefs.mutate(patch, { onError: mutErr })
  const assistant = useAssistant(active?.id)
  const alertsQ = useAlerts()

  useEffect(() => {
    if (!active) return
    if (page === null) { writeUrl(active.id, active.variables); rememberBoard(active.id) } else clearUrl()
  }, [active, page])

  // Apply the saved density and colour, on load and on every change (useUpdatePrefs
  // writes the cache). A layout effect, so nothing is painted in the default colour first.
  useLayoutEffect(() => {
    if (prefs) applyTheme(prefs)
  }, [prefs])

  // "Ask about this board" opens the Chat page to type in; its box exists once the page is shown.
  const typeInChat = useRef(false)
  useEffect(() => {
    if (page === CHAT_PAGE_ID && typeInChat.current) document.getElementById('chat-composer')?.focus()
    typeInChat.current = false
  }, [page])

  if (boardsQ.isLoading || libraryQ.isLoading || prefsQ.isLoading) {
    return <div style={{ padding: 32, color: 'var(--text-soft)' }}>Loading…</div>
  }
  if (boardsQ.isError) {
    return <div style={{ padding: 32, color: 'var(--neg)' }}>Failed to load boards: {(boardsQ.error as Error).message}</div>
  }
  if (!prefs || !active) {
    return <div style={{ padding: 32, color: 'var(--text-soft)' }}>No boards yet. Seed the backend (python -m app.seed_atlas).</div>
  }

  const openBoard = (id: string) => { setActiveId(id); setPage(null) }

  const newBoard = () => createBoard.mutate('New board', {
    onSuccess: (b) => openBoard(b.id),
    onError: mutErr,
  })

  const removeBoard = (id: string) => deleteBoard.mutate(id, {
    onSuccess: () => { if (id === active.id) setActiveId(null); push('Board deleted', 'neutral') },
    onError: mutErr,
  })
  // A question about an alert is a chat of its own, on the Chat page.
  // The toast says so when a button names a step: Beacon helps with it, nothing carries it out.
  const askAbout = (alert: Alert, step?: string) => {
    setPage(CHAT_PAGE_ID)
    if (step) push(`Asking Beacon to help with “${step}”`, 'neutral')
    void assistant.send(alertQuestion(alert, step), true)
  }

  const askBeacon = (text: string) => {
    setPage(CHAT_PAGE_ID)
    void assistant.send(text, true)
  }
  const askAboutBoard = () => {
    typeInChat.current = true
    assistant.newConversation()
    setPage(CHAT_PAGE_ID)
  }
  const openAlert = (alert: Alert) => {
    setOpenAlertId(alert.id)
    setPage(ALERTS_BOARD_ID)
    if (alert.unread) markRead.mutate(alert.id)
  }
  const openFromMenu = (id: string | null) => { setOpenAlertId(null); setPage(id) }

  const alertsUnread = (alertsQ.data ?? []).filter((a) => a.unread).length

  return (
    <>
      <AppShell
        page={page} prefs={prefs} alertsUnread={alertsUnread} onPrefChange={setPref} onOpen={openFromMenu}
      >
        {page === BRIEFING_PAGE_ID ? (
          <BriefingPage board={active} onAskAbout={askAbout} onAsk={askBeacon} onOpenAlert={openAlert}
            onViewAlerts={() => openFromMenu(ALERTS_BOARD_ID)} />
        ) : page === ALERTS_BOARD_ID ? (
          <AlertsBoard onAsk={askAbout} initialId={openAlertId} />
        ) : page === RULES_PAGE_ID ? (
          <RulesPage />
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
            onAsk={askAboutBoard}
            nav={(
              <BoardsBar
                boards={boards} groups={groupsQ.data ?? []} activeId={active.id}
                onSelect={openBoard} onNewBoard={newBoard}
                onNewGroup={() => createGroup.mutate('New group', { onError: mutErr })}
                onExamplesBoard={() => examplesBoard.mutate(undefined, { onSuccess: (b) => openBoard(b.id), onError: mutErr })}
                onQuestionsBoard={() => questionsBoard.mutate(undefined, { onSuccess: (b) => openBoard(b.id), onError: mutErr })}
                onRenameBoard={(id, name) => renameBoard.mutate({ id, name }, { onError: mutErr })}
                onDeleteBoard={removeBoard}
                onMoveBoard={(id, groupId) => moveBoard.mutate({ id, groupId }, { onError: mutErr })}
                onRenameGroup={(id, name) => renameGroup.mutate({ id, name }, { onError: mutErr })}
                onDeleteGroup={(id) => deleteGroup.mutate(id, { onSuccess: () => push('Group deleted', 'neutral'), onError: mutErr })}
              />
            )}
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
                setPage(CHAT_PAGE_ID)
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
