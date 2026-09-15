import { describe, expect, it, vi } from 'vitest'
import { createSseParser } from './assistant'
import type { StreamEvent } from '../types/chat'

function collect() {
  const events: StreamEvent[] = []
  return { events, parser: createSseParser((e) => events.push(e)) }
}

describe('createSseParser', () => {
  it('parses a complete event', () => {
    const { events, parser } = collect()
    parser.push('event: text\ndata: {"delta":"hello"}\n\n')
    expect(events).toEqual([{ type: 'text', data: { delta: 'hello' } }])
  })

  it('parses several events in one chunk', () => {
    const { events, parser } = collect()
    parser.push('event: session\ndata: {"id":"s1"}\n\nevent: text\ndata: {"delta":"hi"}\n\n')
    expect(events.map((e) => e.type)).toEqual(['session', 'text'])
  })

  it('buffers an event split across two chunks', () => {
    // The case that matters: a network chunk boundary can fall anywhere.
    const { events, parser } = collect()
    parser.push('event: text\ndata: {"del')
    expect(events).toHaveLength(0)
    parser.push('ta":"split"}\n\n')
    expect(events).toEqual([{ type: 'text', data: { delta: 'split' } }])
  })

  it('buffers a chunk boundary inside the event separator', () => {
    const { events, parser } = collect()
    parser.push('event: text\ndata: {"delta":"x"}\n')
    expect(events).toHaveLength(0)
    parser.push('\n')
    expect(events).toHaveLength(1)
  })

  it('ignores heartbeat comments', () => {
    const { events, parser } = collect()
    parser.push(': ping\n\n')
    parser.push('event: done\ndata: {}\n\n')
    expect(events.map((e) => e.type)).toEqual(['done'])
  })

  it('survives a malformed frame without dropping the stream', () => {
    const { events, parser } = collect()
    parser.push('event: text\ndata: {not json}\n\n')
    parser.push('event: done\ndata: {}\n\n')
    expect(events.map((e) => e.type)).toEqual(['done'])
  })

  it('flushes a trailing event with no blank line on end()', () => {
    const { events, parser } = collect()
    parser.push('event: done\ndata: {"session_id":"s1"}')
    expect(events).toHaveLength(0)
    parser.end()
    expect(events).toHaveLength(1)
  })

  it('handles an event with no data line', () => {
    const { events, parser } = collect()
    parser.push('event: done\n\n')
    expect(events).toEqual([{ type: 'done', data: {} }])
  })

  it('ignores a data line with no event name', () => {
    const { events, parser } = collect()
    parser.push('data: {"stray":true}\n\n')
    expect(events).toHaveLength(0)
  })
})

describe('streamAssistant', () => {
  it('reports a network failure as an error event rather than throwing', async () => {
    const { streamAssistant } = await import('./assistant')
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('offline')))
    const events: StreamEvent[] = []
    const handle = streamAssistant({ text: 'q' }, (e) => events.push(e))
    await handle.done
    expect(events[0].type).toBe('error')
    vi.unstubAllGlobals()
  })

  it('reports a non-ok response as an error event', async () => {
    const { streamAssistant } = await import('./assistant')
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 500, body: null }))
    const events: StreamEvent[] = []
    const handle = streamAssistant({ text: 'q' }, (e) => events.push(e))
    await handle.done
    expect(events[0].type).toBe('error')
    expect((events[0].data as { message: string }).message).toContain('500')
    vi.unstubAllGlobals()
  })
})
