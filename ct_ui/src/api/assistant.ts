import type { ChatHistory, StreamEvent } from '../types/chat'
import { apiClient } from '../lib/api'

const BASE_URL = import.meta.env.VITE_API_URL || '/api/v1'

/**
 * Parse a stream of SSE text into events.
 *
 * Exported separately from the transport so it can be tested against the awkward
 * cases: an event split across two network chunks, and heartbeat comments, which
 * arrive as `: ping` and are not events.
 */
export function createSseParser(onEvent: (e: StreamEvent) => void) {
  let buffer = ''

  const flush = (block: string) => {
    let name = ''
    let payload = ''
    for (const line of block.split('\n')) {
      if (line.startsWith('event: ')) name = line.slice(7).trim()
      else if (line.startsWith('data: ')) payload += line.slice(6)
      // a line starting with ':' is a comment (the heartbeat); ignore it
    }
    if (!name) return
    try {
      onEvent({ type: name, data: payload ? JSON.parse(payload) : {} } as StreamEvent)
    } catch {
      // A frame we cannot parse is not worth killing the stream over.
    }
  }

  return {
    push(chunk: string) {
      buffer += chunk
      // Events are separated by a blank line. Anything after the last one is a
      // partial event and must stay buffered until the rest arrives.
      let idx = buffer.indexOf('\n\n')
      while (idx !== -1) {
        flush(buffer.slice(0, idx))
        buffer = buffer.slice(idx + 2)
        idx = buffer.indexOf('\n\n')
      }
    },
    end() {
      if (buffer.trim()) flush(buffer)
      buffer = ''
    },
  }
}

export interface StreamBody {
  text: string
  board_id?: string | null
  session_id?: string | null
}

/**
 * Open a streaming turn. Returns an abort handle.
 *
 * `fetch` rather than EventSource: EventSource cannot POST, and the turn needs a body.
 */
export function streamAssistant(
  body: StreamBody,
  onEvent: (e: StreamEvent) => void,
): { abort: () => void; done: Promise<void> } {
  const controller = new AbortController()
  const parser = createSseParser(onEvent)

  const done = (async () => {
    let response: Response
    try {
      response = await fetch(`${BASE_URL}/assistant/stream`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
        signal: controller.signal,
      })
    } catch (e) {
      if ((e as Error).name === 'AbortError') return
      onEvent({ type: 'error', data: { kind: 'network', message: 'Could not reach the assistant.' } })
      return
    }

    if (!response.ok || !response.body) {
      onEvent({
        type: 'error',
        data: { kind: 'network', message: `The assistant returned ${response.status}.` },
      })
      return
    }

    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    try {
      for (;;) {
        const { done: finished, value } = await reader.read()
        if (finished) break
        parser.push(decoder.decode(value, { stream: true }))
      }
      parser.end()
    } catch (e) {
      if ((e as Error).name !== 'AbortError') {
        onEvent({ type: 'error', data: { kind: 'network', message: 'The connection dropped.' } })
      }
    }
  })()

  return { abort: () => controller.abort(), done }
}

export const assistantApi = {
  getHistory: (sessionId: string) =>
    apiClient.get<ChatHistory>(`/assistant/sessions/${sessionId}`),
  deleteSession: (sessionId: string) =>
    apiClient.delete(`/assistant/sessions/${sessionId}`),
  getSuggestions: (boardId?: string | null) =>
    apiClient.get<{ suggestions: string[] }>(
      `/assistant/suggestions${boardId ? `?board_id=${encodeURIComponent(boardId)}` : ''}`,
    ),
}
