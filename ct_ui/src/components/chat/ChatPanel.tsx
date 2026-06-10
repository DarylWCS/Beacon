import { useEffect, useRef, useState } from 'react'
import { Icon, type IconName } from '../ui/Icon'
import type { ChatMessage } from '../../types/chat'

const STARTER = ['On-time delivery KPI', 'Revenue trend for 12 months', 'Top SKUs table', 'Inventory by region', 'Log a maintenance request']

function renderRich(text: string) {
  return text.split(/(\*\*[^*]+\*\*)/g).map((p, i) =>
    p.startsWith('**') && p.endsWith('**')
      ? <strong key={i} style={{ fontWeight: 700 }}>{p.slice(2, -2)}</strong>
      : <span key={i}>{p}</span>)
}

function ThinkingSteps({ steps }: { steps: string[] }) {
  const [n, setN] = useState(0)
  useEffect(() => {
    if (n >= steps.length) return
    const id = setTimeout(() => setN((x) => x + 1), 360)
    return () => clearTimeout(id)
  }, [n, steps.length])
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6, padding: '2px 0' }}>
      {steps.slice(0, n).map((s, i) => (
        <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, color: 'var(--text-soft)', animation: 'slide-in-right .25s ease' }}>
          <span style={{ width: 14, height: 14, borderRadius: 999, background: 'var(--pos-soft)', color: 'var(--pos)', display: 'grid', placeItems: 'center', flex: 'none' }}>
            <Icon name="check" size={9} stroke={3} />
          </span>
          <span className="mono" style={{ fontSize: 11 }}>{s}</span>
        </div>
      ))}
      {n < steps.length && <span className="dots"><i /><i /><i /></span>}
    </div>
  )
}

export function ChatPanel({ messages, busy, onSend }: {
  messages: ChatMessage[]
  busy: boolean
  onSend: (text: string) => void
}) {
  const [text, setText] = useState('')
  const scrollRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (scrollRef.current) scrollRef.current.scrollTop = scrollRef.current.scrollHeight
  }, [messages, busy])
  const submit = () => { const v = text.trim(); if (!v || busy) return; setText(''); onSend(v) }

  return (
    <>
      <div ref={scrollRef} className="chat-scroll scroll">
        {messages.length === 0 && (
          <div className="chat-empty">
            <span className="ai-orb lg"><Icon name="sparkles" size={22} stroke={1.8} /></span>
            <div style={{ fontWeight: 600, fontSize: 14, marginTop: 12 }}>Ask for anything operational</div>
            <p style={{ fontSize: 12.5, color: 'var(--text-soft)', lineHeight: 1.55, margin: '6px 0 0', maxWidth: 250 }}>
              Describe a metric, a query, or a record you want to maintain. I know your data model and will assemble the right card on the active board.
            </p>
          </div>
        )}
        {messages.map((m, i) => (
          <div key={i} className={'msg ' + m.role} style={{ animation: 'slide-in-right .22s ease' }}>
            {m.role === 'user'
              ? <div className="bubble-user">{m.text}</div>
              : (
                <div className="bubble-ai">
                  {m.steps && <div style={{ marginBottom: m.text ? 10 : 0 }}><ThinkingSteps steps={m.steps} /></div>}
                  {m.text && <div style={{ fontSize: 13, lineHeight: 1.55 }}>{renderRich(m.text)}</div>}
                  {m.cardTitle && (
                    <div className="added-chip">
                      <span style={{ width: 26, height: 26, borderRadius: 7, background: 'var(--accent-softer)', color: 'var(--accent)', display: 'grid', placeItems: 'center', flex: 'none' }}>
                        <Icon name={(m.cardIcon ?? 'grid') as IconName} size={14} />
                      </span>
                      <div style={{ minWidth: 0 }}>
                        <div style={{ fontSize: 12, fontWeight: 600, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{m.cardTitle}</div>
                        <div style={{ fontSize: 10.5, color: 'var(--text-faint)' }}>Added to board</div>
                      </div>
                      <Icon name="check" size={14} stroke={2.4} style={{ color: 'var(--pos)', marginLeft: 'auto' }} />
                    </div>
                  )}
                  {m.chips && (
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 10 }}>
                      {m.chips.map((c) => <button key={c} type="button" className="chip" onClick={() => onSend(c)}>{c}</button>)}
                    </div>
                  )}
                </div>
              )}
          </div>
        ))}
        {busy && (
          <div className="msg assistant">
            <div className="bubble-ai" style={{ display: 'inline-flex' }}>
              <span className="dots"><i /><i /><i /></span>
            </div>
          </div>
        )}
      </div>

      <div className="chat-foot">
        {messages.length === 0 && (
          <div className="starter-chips scroll">
            {STARTER.map((s) => <button key={s} type="button" className="chip" onClick={() => onSend(s)}>{s}</button>)}
          </div>
        )}
        <div className="chat-input">
          <textarea
            rows={1} value={text} placeholder="Ask Beacon to build a card…"
            onChange={(e) => setText(e.target.value)}
            onInput={(e) => { const el = e.currentTarget; el.style.height = 'auto'; el.style.height = Math.min(el.scrollHeight, 120) + 'px' }}
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); submit() } }}
          />
          <button type="button" className="send-btn" onClick={submit} disabled={!text.trim() || busy} aria-label="Send" title="Send">
            <Icon name="send" size={16} stroke={2} />
          </button>
        </div>
        <div style={{ fontSize: 10.5, color: 'var(--text-faint)', textAlign: 'center', marginTop: 7 }}>
          Beacon can read your operational data · cards are added to the active board
        </div>
      </div>
    </>
  )
}
