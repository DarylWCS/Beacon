import { useCallback, useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { assistantApi, SESSIONS_KEY, streamAssistant } from '../api/assistant'
import type { Board } from '../types/board'
import type { Card } from '../types/card'
import type { ChatMessage, ChatStep, StreamEvent } from '../types/chat'

/** How long the one-time "AI" badge stays on a newly landed card. */
const BADGE_MS = 2600

/**
 * Drives one conversation.
 *
 * The previous version animated a fake reasoning trace on a 360ms timer and delayed
 * the board update until that animation finished. Both are gone: steps are real
 * events, and a card lands the moment the server says it exists.
 */
export function useAssistant(boardId: string | undefined) {
  const qc = useQueryClient()
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(false)
  const [justAddedId, setJustAddedId] = useState<string | null>(null)
  const [sessionId, setSessionId] = useState<string | null>(null)

  const inflight = useRef<{ abort: () => void } | null>(null)
  /** The stored chat being fetched. */
  const opening = useRef<object | null>(null)
  /** The board the conversation is about. */
  const about = useRef(boardId)
  const timers = useRef<ReturnType<typeof setTimeout>[]>([])

  useEffect(() => () => {
    inflight.current?.abort()
    timers.current.forEach(clearTimeout)
  }, [])

  const newConversation = useCallback(() => {
    inflight.current?.abort()
    inflight.current = null
    opening.current = null
    setMessages([])
    setSessionId(null)
    setBusy(false)
    setLoading(false)
  }, [])

  // A conversation belongs to a board; switching boards starts a fresh one, unless the
  // switch was made to open a chat about that board.
  useEffect(() => {
    if (about.current === boardId) return
    about.current = boardId
    newConversation()
  }, [boardId, newConversation])

  /** Mutate the assistant message currently being streamed (always the last one). */
  const patchLast = useCallback((fn: (m: ChatMessage) => ChatMessage) => {
    setMessages((prev) => {
      if (prev.length === 0) return prev
      const next = prev.slice()
      next[next.length - 1] = fn(next[next.length - 1])
      return next
    })
  }, [])

  const applyCard = useCallback((card: Card) => {
    if (!boardId) return
    qc.setQueryData<Board[]>(['boards'], (prev) =>
      prev?.map((b) =>
        b.id === boardId
          ? {
              ...b,
              cards: b.cards.some((c) => c.id === card.id)
                ? b.cards.map((c) => (c.id === card.id ? { ...card, _new: true } : c))
                : [...b.cards, { ...card, _new: true }],
            }
          : b),
    )
    setJustAddedId(card.id)
    const t = setTimeout(() => {
      // Only clear if this card still owns the badge; a newer add takes it over.
      setJustAddedId((cur) => (cur === card.id ? null : cur))
      qc.setQueryData<Board[]>(['boards'], (prev) =>
        prev?.map((b) =>
          b.id === boardId
            ? { ...b, cards: b.cards.map((c) => (c.id === card.id ? { ...c, _new: false } : c)) }
            : b),
      )
    }, BADGE_MS)
    timers.current.push(t)
  }, [boardId, qc])

  const handle = useCallback((e: StreamEvent) => {
    switch (e.type) {
      case 'session':
        setSessionId(e.data.id)
        break
      case 'step': {
        const step = e.data as ChatStep
        patchLast((m) => {
          const steps = (m.steps ?? []).slice()
          const at = steps.findIndex((s) => s.id === step.id)
          if (at === -1) steps.push(step)
          else steps[at] = step        // the running step becomes done or error
          return { ...m, steps }
        })
        break
      }
      case 'text':
        patchLast((m) => ({ ...m, text: (m.text ?? '') + e.data.delta }))
        break
      case 'sql':
        patchLast((m) => ({ ...m, sql: [...(m.sql ?? []), e.data] }))
        break
      case 'card':
        applyCard(e.data)
        patchLast((m) => ({ ...m, cardTitle: e.data.title, cardIcon: e.data.icon ?? 'grid' }))
        break
      case 'chips':
        patchLast((m) => ({ ...m, chips: e.data.chips }))
        break
      case 'error':
        patchLast((m) => ({ ...m, error: e.data }))
        break
      case 'done':
        patchLast((m) => ({ ...m, streaming: false }))
        break
      default:
        break                          // thinking deltas are not shown yet
    }
  }, [applyCard, patchLast])

  /** Send a message; `fresh` starts a new conversation with it, ending any under way. */
  const send = useCallback(async (raw: string, fresh = false) => {
    const text = raw.trim()
    if (!text || (!fresh && (busy || loading))) return
    if (fresh) newConversation()

    setMessages((m) => [...m, { role: 'user', text },
                        { role: 'assistant', streaming: true, steps: [] }])
    setBusy(true)

    const handle_ = streamAssistant({ text, board_id: boardId ?? null, session_id: fresh ? null : sessionId },
                                    handle)
    inflight.current = handle_
    try {
      await handle_.done
    } finally {
      // A turn that was cut short may end after another chat has opened; leave that alone.
      if (inflight.current === handle_) {
        inflight.current = null
        setBusy(false)
        patchLast((m) => ({ ...m, streaming: false }))
      }
      void qc.invalidateQueries({ queryKey: SESSIONS_KEY })
    }
  }, [boardId, busy, handle, loading, newConversation, patchLast, qc, sessionId])

  const stop = useCallback(() => {
    inflight.current?.abort()
    inflight.current = null
    setBusy(false)
    patchLast((m) => ({ ...m, streaming: false }))
  }, [patchLast])

  /** Open a stored conversation. `forBoard` is the board it is about, when opening it
   *  switches boards too. The last one asked for wins. */
  const loadSession = useCallback(async (id: string, forBoard: string | undefined = boardId) => {
    newConversation()
    const mine = {}
    opening.current = mine
    about.current = forBoard
    setLoading(true)
    try {
      const history = await assistantApi.getHistory(id)
      if (opening.current !== mine) return
      setSessionId(history.id)
      setMessages(history.messages.map((m) => ({
        role: m.role,
        text: m.text,
        steps: (m.steps ?? []).map((label, i) => ({ id: `h${i}`, label, status: 'done' as const })),
        sql: (m.sql ?? []).map((sql) => ({ sql })),
      })))
    } finally {
      if (opening.current === mine) {
        opening.current = null
        setLoading(false)
      }
    }
  }, [boardId, newConversation])

  return { messages, busy, loading, justAddedId, sessionId, send, stop, newConversation, loadSession }
}
