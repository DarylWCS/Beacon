import type { Card } from './card'

/** One tool call, as the user sees it. Real steps from the server, not a timed guess. */
export interface ChatStep {
  id: string
  label: string
  status: 'running' | 'done' | 'error'
}

/** A query the assistant ran, shown behind a disclosure so a wrong one is visible. */
export interface ChatSql {
  sql: string
  rows?: number | null
  ms?: number | null
}

export type ChatErrorKind =
  | 'provider'
  | 'refusal'
  | 'max_tokens'
  | 'tool_rounds'
  | 'internal'
  | 'network'

export interface ChatError {
  kind: ChatErrorKind
  message: string
}

export interface ChatMessage {
  role: 'user' | 'assistant'
  text?: string
  steps?: ChatStep[]
  sql?: ChatSql[]
  chips?: string[]
  error?: ChatError
  cardTitle?: string
  cardIcon?: string
  /** Set while the turn is still streaming, so the panel can show a caret. */
  streaming?: boolean
}

/** SSE frames from POST /assistant/stream. */
export type StreamEvent =
  | { type: 'session'; data: { id: string } }
  | { type: 'step'; data: ChatStep }
  | { type: 'text'; data: { delta: string } }
  | { type: 'thinking'; data: { delta: string } }
  | { type: 'sql'; data: ChatSql }
  | { type: 'card'; data: Card }
  | { type: 'chips'; data: { chips: string[] } }
  | { type: 'error'; data: ChatError }
  | { type: 'done'; data: { usage?: Record<string, number>; session_id?: string } }

/** The non-streaming envelope, still served by POST /assistant/message. */
export interface AssistantResponse {
  trace: string[]
  reply: string
  card: Card | null
  chips: string[] | null
}

export interface ChatHistoryMessage {
  role: 'user' | 'assistant'
  text: string
  steps?: string[]
  sql?: string[]
}

/** One of the reader's chats, as the list shows it. */
export interface ChatSessionSummary {
  id: string
  title: string | null
  board_id: string | null
  last_activity_at: string
}

export interface ChatHistory {
  id: string
  title: string | null
  board_id: string | null
  messages: ChatHistoryMessage[]
}
