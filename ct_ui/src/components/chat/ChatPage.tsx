import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { assistantApi, SESSIONS_KEY } from '../../api/assistant'
import { chatWhen, isToday } from '../../lib/chatTime'
import { ChatPanel } from './ChatPanel'
import { DATE_KEY, variableLabel } from '../../lib/boardScope'
import { shortDay } from '../../lib/format'
import type { Board } from '../../types/board'
import type { ChatMessage, ChatSessionSummary } from '../../types/chat'

const UNTITLED = 'Untitled chat'

/**
 * The chat as a page: the reader's chats on the left, the open one beside it. It is the
 * same conversation the docked chat shows, so moving between the two loses nothing.
 */
export function ChatPage({ board, boards, messages, busy, loading, sessionId, onSend, onStop, onNew, onOpen }: {
  /** The board the open chat is about: its cards land there and its variables apply. */
  board: Board
  boards: Board[]
  messages: ChatMessage[]
  busy: boolean
  loading?: boolean
  sessionId: string | null
  onSend: (text: string) => void
  onStop: () => void
  onNew: () => void
  onOpen: (chat: ChatSessionSummary) => void
}) {
  const { data: chats, isError } = useQuery({ queryKey: SESSIONS_KEY, queryFn: assistantApi.listSessions })
  // Only used on narrow screens, where the list would push the chat off the page.
  const [listOpen, setListOpen] = useState(false)

  const boardName = (id: string | null) => boards.find((b) => b.id === id)?.name
  const title = chats?.find((c) => c.id === sessionId)?.title
    ?? messages.find((m) => m.role === 'user')?.text
    ?? (sessionId ? UNTITLED : 'New chat')
  const groups = [
    { name: 'Today', items: (chats ?? []).filter((c) => isToday(c.last_activity_at)) },
    { name: 'Earlier', items: (chats ?? []).filter((c) => !isToday(c.last_activity_at)) },
  ].filter((g) => g.items.length > 0)

  const startNew = () => {
    onNew()
    setListOpen(false)
    document.getElementById('chat-composer')?.focus()
  }

  return (
    <div className="chat-page">
      <aside className="chat-list" aria-label="Chats">
        <div className="page-head"><h1>Chat</h1></div>
        <button type="button" className="btn-primary" onClick={startNew}>New chat</button>
        <button type="button" className="btn-outline chat-list-toggle" aria-expanded={listOpen} onClick={() => setListOpen((o) => !o)}>
          {listOpen ? 'Hide chats' : 'Show chats'}
        </button>
        <div className={'chat-list-items scroll' + (listOpen ? ' is-open' : '')}>
          {isError && !chats && <p className="feed-note">Your chats are unavailable.</p>}
          {chats?.length === 0 && <p className="feed-note">No chats yet.</p>}
          {groups.map((g) => (
            <section key={g.name} aria-label={g.name}>
              <h2>{g.name}</h2>
              {g.items.map((c) => (
                <button key={c.id} type="button" className="chat-list-item" aria-current={c.id === sessionId ? 'true' : undefined}
                  onClick={() => { setListOpen(false); if (c.id !== sessionId) onOpen(c) }}>
                  <span className="chat-list-title">{c.title ?? UNTITLED}</span>
                  <span className="chat-list-meta">
                    {[chatWhen(c.last_activity_at), boardName(c.board_id)].filter(Boolean).join(' · ')}
                  </span>
                </button>
              ))}
            </section>
          ))}
        </div>
      </aside>

      <section className="chat-main" aria-label="Conversation">
        <div className="chat-main-head">
          <h2 title={title}>{title}</h2>
          <span className="chat-scope">Board: {board.name}</span>
          {(board.variables ?? []).filter((v) => v.value).map((v) => (
            <span key={v.key} className="chat-scope">
              {variableLabel(v)} {v.key === DATE_KEY ? shortDay(v.value!) : v.value}
            </span>
          ))}
        </div>
        <ChatPanel messages={messages} busy={busy} loading={loading} boardId={board.id} onSend={onSend} onStop={onStop} />
      </section>
    </div>
  )
}
