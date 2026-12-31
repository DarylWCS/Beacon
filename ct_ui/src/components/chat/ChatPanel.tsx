import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { assistantApi } from '../../api/assistant'
import { BeaconMark } from '../ui/BeaconMark'
import { Icon, type IconName } from '../ui/Icon'
import { Markdown } from './Markdown'
import { SqlDisclosure } from './SqlDisclosure'
import { StepList } from './StepList'
import type { ChatErrorKind, ChatMessage } from '../../types/chat'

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
const PIN_REQUEST = 'Add that answer to this board as a card.'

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
    onSend(v)
  }

  const starters = suggestions?.suggestions ?? []
  const empty = messages.length === 0 && !loading
  // Only the latest answer can be pinned: "that answer" would mean something else further up.
  const last = messages.at(-1)
  const canPin = !busy && last?.role === 'assistant' && !!last.text && !!last.sql?.length && !last.cardTitle && !last.error

  return (
    <>
      <div ref={scrollRef} className="chat-scroll scroll">
        {loading && <p className="chat-loading">Loading…</p>}
        {empty && (
          <div className="chat-empty">
            <BeaconMark size={72} decorative />
            <div style={{ fontWeight: 800, fontSize: 18, marginTop: 12 }}>Ask about your operation</div>
            <p style={{ fontSize: 14, color: 'var(--text-soft)', lineHeight: 1.55, margin: '6px 0 0', maxWidth: 320 }}>
              I can answer questions from the warehouse data, or build a card on this board.
              I will show you the query behind any number.
            </p>
          </div>
        )}

        {messages.map((m, i) => (
          <div key={i} className={'msg ' + m.role} style={{ animation: 'slide-in-right .22s ease' }}>
            {m.role === 'user' ? (
              <div className="bubble-user">{m.text}</div>
            ) : (
              <>
              <BeaconMark size={28} />
              <div className="bubble-ai">
                {m.steps && m.steps.length > 0 && <StepList steps={m.steps} />}

                {m.text && (
                  <div className="chat-body">
                    <Markdown text={m.text} />
                    {m.streaming && <span className="caret" />}
                  </div>
                )}

                {m.sql && m.sql.length > 0 && <SqlDisclosure items={m.sql} />}

                {canPin && i === messages.length - 1 && (
                  <div className="chat-actions">
                    <button type="button" className="btn-outline" onClick={() => onSend(PIN_REQUEST)}>Pin to board</button>
                  </div>
                )}

                {m.error && (
                  <div className={`chat-error ${m.error.kind}`}>
                    <Icon name="alert" size={13} />
                    <div>
                      <div style={{ fontWeight: 600 }}>{ERROR_COPY[m.error.kind] ?? 'Something went wrong.'}</div>
                      <div style={{ fontSize: 12, color: 'var(--text-faint)', marginTop: 2 }}>
                        {m.error.message}
                      </div>
                    </div>
                  </div>
                )}

                {m.cardTitle && (
                  <div className="added-chip">
                    <span style={{ width: 26, height: 26, borderRadius: 999, background: 'var(--accent-soft)', color: 'var(--accent-strong)', display: 'grid', placeItems: 'center', flex: 'none' }}>
                      <Icon name={(m.cardIcon ?? 'grid') as IconName} size={14} />
                    </span>
                    <div style={{ minWidth: 0 }}>
                      <div style={{ fontSize: 12, fontWeight: 600, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{m.cardTitle}</div>
                      <div style={{ fontSize: 12, color: 'var(--text-faint)' }}>Added to board</div>
                    </div>
                    <Icon name="check" size={14} stroke={2.4} style={{ color: 'var(--pos)', marginLeft: 'auto' }} />
                  </div>
                )}

                {m.chips && (
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 10 }}>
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
              </>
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
            id="chat-composer"
            rows={1}
            value={text}
            aria-label="Message"
            placeholder="Ask a question, or describe a card…"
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
            <button type="button" className="send-btn stop" onClick={onStop} aria-label="Stop" title="Stop">
              <Icon name="x" size={16} stroke={2} />
            </button>
          ) : (
            <button type="button" className="send-btn" onClick={submit} disabled={!text.trim() || busy || loading} aria-label="Send" title="Send">
              <Icon name="send" size={16} stroke={2} />
            </button>
          )}
        </div>
        <div style={{ fontSize: 12, color: 'var(--text-faint)', textAlign: 'center', marginTop: 7 }}>
          Answers come from your warehouse data · check the query on anything that matters
        </div>
      </div>
    </>
  )
}
