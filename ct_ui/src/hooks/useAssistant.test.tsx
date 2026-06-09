import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { renderHook, act } from '@testing-library/react'
import { QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { makeClient } from '../test/queryWrapper'
import { useAssistant } from './useAssistant'
import { atlasApi } from '../api/atlas'
import type { Board } from '../types/board'
import type { Card } from '../types/card'

function wrapper(client = makeClient()) {
  return ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

const CARD = { id: 'c9', key: 'otd', type: 'kpi', title: 'On-time delivery', span: 1, position: 5, data: {} } as Card

beforeEach(() => vi.restoreAllMocks())
afterEach(() => vi.useRealTimers())

describe('useAssistant', () => {
  it('ignores empty input', async () => {
    const spy = vi.spyOn(atlasApi, 'sendAssistantMessage')
    const { result } = renderHook(() => useAssistant('b1'), { wrapper: wrapper() })
    await act(async () => { await result.current.send('   ') })
    expect(spy).not.toHaveBeenCalled()
    expect(result.current.messages).toHaveLength(0)
  })

  it('on a talk response, appends the user message then the reply with chips', async () => {
    vi.spyOn(atlasApi, 'sendAssistantMessage').mockResolvedValue({
      trace: [], reply: 'Try asking for a metric', card: null, chips: ['On-time delivery KPI'],
    })
    const { result } = renderHook(() => useAssistant('b1'), { wrapper: wrapper() })
    await act(async () => { await result.current.send('hello') })
    expect(result.current.messages[0]).toMatchObject({ role: 'user', text: 'hello' })
    expect(result.current.messages[1]).toMatchObject({ role: 'assistant', text: 'Try asking for a metric', chips: ['On-time delivery KPI'] })
    expect(result.current.justAddedId).toBeNull()
  })

  it('on a card response, appends the trace+reply and (after the trace) injects the card with _new and flags it', async () => {
    vi.useFakeTimers()
    vi.spyOn(atlasApi, 'sendAssistantMessage').mockResolvedValue({
      trace: ['Parsed metric', 'Building KPI card'], reply: 'Done — added **On-time delivery**', card: CARD, chips: null,
    })
    const client = makeClient()
    client.setQueryData<Board[]>(['boards'], [{ id: 'b1', name: 'Ops', icon: 'home', position: 0, cards: [] }])
    const { result } = renderHook(() => useAssistant('b1'), { wrapper: wrapper(client) })

    await act(async () => { await result.current.send('on-time delivery') })
    expect(result.current.messages.at(-1)).toMatchObject({ role: 'assistant', cardTitle: 'On-time delivery' })
    expect(client.getQueryData<Board[]>(['boards'])![0].cards).toHaveLength(0)

    await act(async () => { vi.advanceTimersByTime(1100) })
    const cards = client.getQueryData<Board[]>(['boards'])![0].cards
    expect(cards.map((c) => c.id)).toContain('c9')
    expect(cards.find((c) => c.id === 'c9')!._new).toBe(true)
    expect(result.current.justAddedId).toBe('c9')
  })
})
