import { QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { makeClient } from '../test/queryWrapper'
import { useAssistant } from './useAssistant'
import type { Board } from '../types/board'
import type { Card } from '../types/card'
import type { StreamEvent } from '../types/chat'

/**
 * Rewritten for the streaming hook.
 *
 * The old version asserted the timer choreography: a trace animated on a 360ms timer,
 * with the card withheld until it finished. Both are gone. A card now lands the moment
 * the server says it exists, which is what the first test here pins.
 */

const streamMock = vi.hoisted(() => vi.fn())
const historyMock = vi.hoisted(() => vi.fn())

vi.mock('../api/assistant', () => ({
  SESSIONS_KEY: ['assistant-sessions'],
  streamAssistant: streamMock,
  assistantApi: {
    getHistory: historyMock,
    deleteSession: vi.fn(),
    getSuggestions: vi.fn().mockResolvedValue({ suggestions: [] }),
  },
}))

const CARD = {
  id: 'c9', key: 'ai_metric', type: 'kpi', title: 'Picks', span: 1, position: 5, data: {},
} as Card

/** Replay a scripted event list into the hook's handler, then resolve. */
function script(events: StreamEvent[]) {
  streamMock.mockImplementation((_body: unknown, onEvent: (e: StreamEvent) => void) => ({
    abort: vi.fn(),
    done: (async () => { for (const e of events) onEvent(e) })(),
  }))
}

function wrapper(client = makeClient()) {
  return ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
}

beforeEach(() => { streamMock.mockReset() })
afterEach(() => { vi.useRealTimers() })

describe('useAssistant', () => {
  it('ignores empty input', async () => {
    const { result } = renderHook(() => useAssistant('b1'), { wrapper: wrapper() })
    await act(async () => { await result.current.send('   ') })
    expect(streamMock).not.toHaveBeenCalled()
    expect(result.current.messages).toHaveLength(0)
  })

  it('appends the user turn and streams text into the assistant turn', async () => {
    script([
      { type: 'session', data: { id: 's1' } },
      { type: 'text', data: { delta: 'There are ' } },
      { type: 'text', data: { delta: '221,851 tasks.' } },
      { type: 'done', data: {} },
    ])
    const { result } = renderHook(() => useAssistant('b1'), { wrapper: wrapper() })
    await act(async () => { await result.current.send('how many tasks?') })

    expect(result.current.messages[0]).toMatchObject({ role: 'user', text: 'how many tasks?' })
    expect(result.current.messages[1]).toMatchObject({
      role: 'assistant', text: 'There are 221,851 tasks.',
    })
    expect(result.current.sessionId).toBe('s1')
  })

  it('lands a card immediately, with no timer in between', async () => {
    script([
      { type: 'session', data: { id: 's1' } },
      { type: 'card', data: CARD },
      { type: 'done', data: {} },
    ])
    const client = makeClient()
    client.setQueryData<Board[]>(['boards'],
      [{ id: 'b1', name: 'Ops', icon: 'home', position: 0, cards: [] }])
    const { result } = renderHook(() => useAssistant('b1'), { wrapper: wrapper(client) })

    await act(async () => { await result.current.send('add a picks kpi') })

    const cards = client.getQueryData<Board[]>(['boards'])![0].cards
    expect(cards.map((c) => c.id)).toContain('c9')
    expect(cards.find((c) => c.id === 'c9')!._new).toBe(true)
    expect(result.current.justAddedId).toBe('c9')
    expect(result.current.messages.at(-1)).toMatchObject({ cardTitle: 'Picks' })
  })

  it('clears the new-card badge after its window', async () => {
    vi.useFakeTimers()
    script([{ type: 'card', data: CARD }, { type: 'done', data: {} }])
    const client = makeClient()
    client.setQueryData<Board[]>(['boards'],
      [{ id: 'b1', name: 'Ops', icon: 'home', position: 0, cards: [] }])
    const { result } = renderHook(() => useAssistant('b1'), { wrapper: wrapper(client) })

    await act(async () => { await result.current.send('add a card') })
    expect(result.current.justAddedId).toBe('c9')

    await act(async () => { vi.advanceTimersByTime(3000) })
    expect(result.current.justAddedId).toBeNull()
    expect(client.getQueryData<Board[]>(['boards'])![0].cards[0]._new).toBe(false)
  })

  it('records steps and updates one in place as it completes', async () => {
    script([
      { type: 'step', data: { id: 't1', label: 'Ran a query', status: 'running' } },
      { type: 'step', data: { id: 't1', label: 'Ran a query · 2 rows', status: 'done' } },
      { type: 'done', data: {} },
    ])
    const { result } = renderHook(() => useAssistant('b1'), { wrapper: wrapper() })
    await act(async () => { await result.current.send('q') })

    const steps = result.current.messages.at(-1)!.steps!
    expect(steps).toHaveLength(1)
    expect(steps[0]).toMatchObject({ status: 'done', label: 'Ran a query · 2 rows' })
  })

  it('collects the queries it ran', async () => {
    script([
      { type: 'sql', data: { sql: 'SELECT 1', rows: 1, ms: 4 } },
      { type: 'done', data: {} },
    ])
    const { result } = renderHook(() => useAssistant('b1'), { wrapper: wrapper() })
    await act(async () => { await result.current.send('q') })
    expect(result.current.messages.at(-1)!.sql).toHaveLength(1)
  })

  it('keeps an error on the message rather than throwing', async () => {
    script([
      { type: 'error', data: { kind: 'refusal', message: 'Declined.' } },
      { type: 'done', data: {} },
    ])
    const { result } = renderHook(() => useAssistant('b1'), { wrapper: wrapper() })
    await act(async () => { await result.current.send('q') })
    expect(result.current.messages.at(-1)!.error).toMatchObject({ kind: 'refusal' })
    expect(result.current.busy).toBe(false)
  })

  it('sends the session id on a follow-up so the turn continues the conversation', async () => {
    script([{ type: 'session', data: { id: 's1' } }, { type: 'done', data: {} }])
    const { result } = renderHook(() => useAssistant('b1'), { wrapper: wrapper() })
    await act(async () => { await result.current.send('first') })
    await act(async () => { await result.current.send('second') })
    expect(streamMock.mock.calls[1][0]).toMatchObject({ session_id: 's1', board_id: 'b1' })
  })

  it('clears the conversation on request', async () => {
    script([{ type: 'session', data: { id: 's1' } }, { type: 'done', data: {} }])
    const { result } = renderHook(() => useAssistant('b1'), { wrapper: wrapper() })
    await act(async () => { await result.current.send('q') })
    act(() => { result.current.newConversation() })
    expect(result.current.messages).toHaveLength(0)
    expect(result.current.sessionId).toBeNull()
  })

  it('starts a fresh conversation when the board changes', async () => {
    script([{ type: 'session', data: { id: 's1' } }, { type: 'done', data: {} }])
    const { result, rerender } = renderHook(({ id }) => useAssistant(id), {
      wrapper: wrapper(), initialProps: { id: 'b1' },
    })
    await act(async () => { await result.current.send('q') })
    expect(result.current.messages).toHaveLength(2)

    rerender({ id: 'b2' })
    await waitFor(() => expect(result.current.messages).toHaveLength(0))
    expect(result.current.sessionId).toBeNull()
  })

  it('can start a new conversation with a question', async () => {
    script([{ type: 'session', data: { id: 's1' } }, { type: 'done', data: {} }])
    const { result } = renderHook(() => useAssistant('b1'), { wrapper: wrapper() })
    await act(async () => { await result.current.send('first') })
    await act(async () => { await result.current.send('about this alert', true) })
    expect(streamMock.mock.calls[1][0]).toMatchObject({ session_id: null })
    expect(result.current.messages.map((m) => m.text)).toEqual(['about this alert', undefined])
  })

  it('stop aborts the in-flight turn', async () => {
    const abort = vi.fn()
    streamMock.mockImplementation(() => ({ abort, done: new Promise<void>(() => {}) }))
    const { result } = renderHook(() => useAssistant('b1'), { wrapper: wrapper() })
    act(() => { void result.current.send('q') })
    await waitFor(() => expect(result.current.busy).toBe(true))
    act(() => { result.current.stop() })
    expect(abort).toHaveBeenCalled()
    expect(result.current.busy).toBe(false)
  })

  const stored = (id: string) => ({ id, title: id, board_id: 'b2', messages: [
    { role: 'user', text: 'late?' }, { role: 'assistant', text: `answer ${id}`, steps: ['Ran a query'], sql: ['SELECT 1'] }] })

  it('opens a stored chat with its queries, and keeps it through the switch to its board', async () => {
    historyMock.mockImplementation(async (id: string) => stored(id))
    const { result, rerender } = renderHook(({ id }) => useAssistant(id), { wrapper: wrapper(), initialProps: { id: 'b1' } })
    await act(async () => {
      const opening = result.current.loadSession('s1', 'b2')
      rerender({ id: 'b2' })
      await opening
    })
    expect(result.current.sessionId).toBe('s1')
    expect(result.current.loading).toBe(false)
    expect(result.current.messages[1]).toMatchObject({ text: 'answer s1', sql: [{ sql: 'SELECT 1' }] })
  })

  it('shows the last chat asked for when an earlier one arrives late', async () => {
    const arrive: Record<string, () => void> = {}
    historyMock.mockImplementation((id: string) => new Promise((r) => { arrive[id] = () => r(stored(id)) }))
    const { result } = renderHook(() => useAssistant('b1'), { wrapper: wrapper() })
    await act(async () => { void result.current.loadSession('s1'); void result.current.loadSession('s2') })
    await act(async () => { arrive.s2(); arrive.s1() })
    expect(result.current.sessionId).toBe('s2')
  })

  it('stops waiting when a chat cannot be opened', async () => {
    historyMock.mockRejectedValue(new Error('gone'))
    const { result } = renderHook(() => useAssistant('b1'), { wrapper: wrapper() })
    await act(async () => { await expect(result.current.loadSession('s1')).rejects.toThrow('gone') })
    expect(result.current.loading).toBe(false)
    expect(result.current.sessionId).toBeNull()
  })
})
