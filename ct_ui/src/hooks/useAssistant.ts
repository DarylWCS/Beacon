import { useCallback, useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { atlasApi } from '../api/atlas'
import type { Board } from '../types/board'
import type { ChatMessage } from '../types/chat'

const STEP_MS = 360
const BADGE_MS = 2600

export function useAssistant(boardId: string | undefined) {
  const qc = useQueryClient()
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [busy, setBusy] = useState(false)
  const [justAddedId, setJustAddedId] = useState<string | null>(null)
  const timers = useRef<ReturnType<typeof setTimeout>[]>([])

  useEffect(() => () => { timers.current.forEach(clearTimeout) }, [])

  const send = useCallback(async (raw: string) => {
    const text = raw.trim()
    if (!text || busy || !boardId) return
    setMessages((m) => [...m, { role: 'user', text }])
    setBusy(true)
    try {
      const res = await atlasApi.sendAssistantMessage(text, boardId)
      setBusy(false)
      if (res.card) {
        const card = res.card
        setMessages((m) => [...m, {
          role: 'assistant', steps: res.trace, text: res.reply,
          cardTitle: card.title, cardIcon: card.icon ?? 'grid',
        }])
        const traceMs = res.trace.length * STEP_MS + 250
        const t1 = setTimeout(() => {
          qc.setQueryData<Board[]>(['boards'], (prev) =>
            prev?.map((b) => (b.id === boardId
              ? { ...b, cards: b.cards.some((c) => c.id === card.id) ? b.cards : [...b.cards, { ...card, _new: true }] }
              : b)))
          setJustAddedId(card.id)
          const t2 = setTimeout(() => {
            // only clear if this card is still the highlighted one — a newer
            // assistant add within the badge window owns the badge now
            setJustAddedId((cur) => (cur === card.id ? null : cur))
            qc.setQueryData<Board[]>(['boards'], (prev) =>
              prev?.map((b) => (b.id === boardId
                ? { ...b, cards: b.cards.map((c) => (c.id === card.id ? { ...c, _new: false } : c)) }
                : b)))
          }, BADGE_MS)
          timers.current.push(t2)
        }, traceMs)
        timers.current.push(t1)
      } else {
        setMessages((m) => [...m, { role: 'assistant', text: res.reply, chips: res.chips ?? undefined }])
      }
    } catch {
      setBusy(false)
      setMessages((m) => [...m, { role: 'assistant', text: 'Sorry — I could not build that just now. Please try again.' }])
    }
  }, [boardId, busy, qc])

  return { messages, busy, justAddedId, send }
}
