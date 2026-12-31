import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { assistantApi } from '../../api/assistant'
import { BeaconMark } from '../ui/BeaconMark'
import { Button } from '../ui/Button'
import { Icon, type IconName } from '../ui/Icon'
import { AnswerMeta } from './AnswerMeta'
import { Markdown } from './Markdown'
import { SqlBodies } from './SqlDisclosure'
import type { ChatErrorKind, ChatMessage, ChatSql } from '../../types/chat'

/** What each failure means, in the user's terms rather than the system's. */
const ERROR_COPY: Record<ChatErrorKind, string> = {
  provider: 'The assistant is not configured yet.',
  refusal: 'I was not able to answer that one.',
  max_tokens: 'That answer got too long. Try asking for a narrower slice.',
  tool_rounds: 'I could not work that out in a reasonable number of steps. Try a narrower question.',
  internal: 'Something went wrong on my side.',
  network: 'I lost the connection.',
}

/** Sent as the reader's next message: the assistant builds the card, as it would if asked. */
const ADD_REQUEST = 'Add that answer to this board as a card.'

export function ChatPanel({ messages, busy, loading = false, boardId, onSend, onStop, onNew }: {
  messages: ChatMessage[]
  busy: boolean
  /** A stored chat is being fetched. */
  loading?: boolean
  boardId?: string
  onSend: (text: string) => void
  onStop?: () => void
  onNew?: () => void
}) {
  const [text, setText] = useState('')
  const scrollRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)

  const { data: suggestions } = useQuery({
    queryKey: ['assistant-suggestions', boardId ?? null],
    queryFn: () => assistantApi.getSuggestions(boardId),
    staleTime: 5 * 60 * 1000,
  })

  useEffect(() => {
    if (scrollRef.current) scrollRef.current.scrollTop = scrollRef.current.scrollHeight
  }, [messages, busy])

  const submit = () => {
    const v = text.trim()
    if (!v || busy || loading) return
    setText('')
    if (inputRef.current) inputRef.current.style.height = 'auto'
    onSend(v)
  }

  const starters = suggestions?.suggestions ?? []
  const empty = messages.length === 0 && !loading
  // Only the latest answer can become a card: "that answer" would mean something else further up.
  const last = messages.at(-1)
  const canAdd = !busy && last?.role === 'assistant' && !!last.text && !!last.sql?.length && !last.cardTitle && !last.error

  return (
    <>
      <div ref={scrollRef} className="chat-scroll scroll">
        {loading && <p className="chat-loading">Loading…</p>}
        {empty && (
          <div className="chat-empty">
            <BeaconMark size={56} decorative />
            <p className="statement">Ask about your operation</p>
            <p>
              I can answer questions from the warehouse data, or build a card on this board.
              I will show you the query behind any number.
            </p>
          </div>
        )}

        {messages.map((m, i) => (
          <div key={`${i}-${messages[i - 1]?.text ?? ''}`} className={'msg ' + m.role} style={{ animation: 'slide-in-right .22s ease' }}>
            {m.role === 'user' ? (
              <div className="bubble-user">{m.text}</div>
            ) : (
              <div className="bubble-ai">
                <AnswerMeta message={m} />

                {m.text && (
                  <div className="chat-body">
                    <Markdown text={m.text} lead />
                    {m.streaming && <span className="caret" />}
                  </div>
                )}

                {m.cardTitle && (
                  <div className="added-card">
                    <Icon name={(m.cardIcon ?? 'grid') as IconName} size={18} />
                    <div>
                      <div className="added-card-title">{m.cardTitle}</div>
                      <div>Added to board</div>
                    </div>
                    <Icon name="check" size={16} stroke={2.4} style={{ color: 'var(--pos)', marginLeft: 'auto', flex: 'none' }} />
                  </div>
                )}

                {m.error && (
                  <div className={`chat-error ${m.error.kind}`}>
                    <Icon name="alert" size={16} />
                    <div>
                      <strong>{ERROR_COPY[m.error.kind] ?? 'Something went wrong.'}</strong>
                      <div className="chat-error-detail">{m.error.message}</div>
                    </div>
                  </div>
                )}

                <AnswerActions sql={m.sql ?? []}
                  onAdd={canAdd && i === messages.length - 1 ? () => onSend(ADD_REQUEST) : undefined} />

                {m.chips && (
                  <div className="action-row">
                    {m.chips.map((c) => (
                      <button key={c} type="button" className="chip" onClick={() => onSend(c)}>{c}</button>
                    ))}
                  </div>
                )}

                {/* Nothing has arrived yet: show that work has started, not a fake trace. */}
                {m.streaming && !m.text && (!m.steps || m.steps.length === 0) && (
                  <span className="dots"><i /><i /><i /></span>
                )}
              </div>
            )}
          </div>
        ))}
      </div>

      <div className="chat-foot">
        {empty && starters.length > 0 && (
          <div className="starter-chips scroll">
            {starters.map((s) => (
              <button key={s} type="button" className="chip" onClick={() => onSend(s)}>{s}</button>
            ))}
          </div>
        )}

        {messages.length > 0 && onNew && !busy && (
          <button type="button" className="chat-new" onClick={onNew}>
            <Icon name="plus" size={14} /> New chat
          </button>
        )}

        <div className="chat-input">
          <textarea
            ref={inputRef}
            id="chat-composer"
            rows={1}
            value={text}
            aria-label="Message"
            placeholder={messages.length ? 'Ask a follow-up' : 'Ask a question, or describe a card…'}
            onChange={(e) => setText(e.target.value)}
            onInput={(e) => {
              const el = e.currentTarget
              el.style.height = 'auto'
              el.style.height = Math.min(el.scrollHeight, 120) + 'px'
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); submit() }
            }}
          />
          {busy && onStop ? (
            <Button variant="outline" onClick={onStop}>Stop</Button>
          ) : (
            <Button variant="dark" onClick={submit} disabled={!text.trim() || busy || loading}>Send</Button>
          )}
        </div>
        <p className="chat-hint">
          Answers come from your warehouse data · check the query on anything that matters
        </p>
      </div>
    </>
  )
}

/** The buttons under an answer, and its queries once asked for. */
function AnswerActions({ sql, onAdd }: { sql: ChatSql[]; onAdd?: () => void }) {
  const [open, setOpen] = useState(false)
  if (!onAdd && !sql.length) return null
  return (
    <div>
      <div className="action-row">
        {onAdd && <Button variant="outline" onClick={onAdd}>Add as card</Button>}
        {sql.length > 0 && (
          <Button variant="text" aria-expanded={open} onClick={() => setOpen((o) => !o)}>{open ? 'Hide' : 'Show'} the SQL</Button>
        )}
      </div>
      {open && <SqlBodies items={sql} />}
    </div>
  )
}
