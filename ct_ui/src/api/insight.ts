import { apiClient } from '../lib/api'
import type { BoardScope } from '../lib/boardScope'
import type { ChatSql, ChatStep } from '../types/chat'
import type { Card, InsightResult, InsightRunDetail } from '../types/card'
import { streamSse } from './assistant'

/** SSE frames from POST /cards/{id}/insight/plan and /run (ct_api app/api/routes/insight.py). */
export type InsightEvent =
  | { type: 'step'; data: ChatStep }
  | { type: 'text'; data: { delta: string } }
  | { type: 'thinking'; data: { delta: string } }
  | { type: 'sql'; data: ChatSql }
  | { type: 'plan'; data: { saved: 'plan'; version: number; steps: number } }
  | { type: 'result'; data: InsightResult }
  | { type: 'error'; data: { kind: string; message: string } }
  | { type: 'done'; data: { cached?: boolean; run_id?: string } }

export interface InsightRunRow {
  id: string
  kind: 'plan' | 'run'
  status: string
  started_at: string
  headline?: string | null
  result_status?: string | null
  usage?: Record<string, number> | null
  error?: string | null
}

/** The viewer's board values, as the card routes read them (?as_of=&var=k:v). */
export function scopeQuery(scope: BoardScope, extra: Record<string, string> = {}): string {
  const q = new URLSearchParams(extra)
  if (scope.asOf) q.set('as_of', scope.asOf)
  for (const [k, v] of Object.entries(scope.values)) q.append('var', `${k}:${v}`)
  const s = q.toString()
  return s ? `?${s}` : ''
}

export const insightApi = {
  plan: (cardId: string, scope: BoardScope, onEvent: (e: InsightEvent) => void, auto = false) =>
    streamSse<InsightEvent>(`/cards/${cardId}/insight/plan${scopeQuery(scope, auto ? { auto: 'true' } : {})}`,
      undefined, onEvent, 'The planner'),
  openChat: (cardId: string) => apiClient.post<{ session_id: string }>(`/cards/${cardId}/insight/chat`),
  run: (cardId: string, scope: BoardScope, force: boolean, onEvent: (e: InsightEvent) => void) =>
    streamSse<InsightEvent>(
      `/cards/${cardId}/insight/run${scopeQuery(scope, force ? { force: 'true' } : {})}`,
      undefined, onEvent, 'The card'),
  runs: (cardId: string, limit = 10) =>
    apiClient.get<InsightRunRow[]>(`/cards/${cardId}/insight/runs?limit=${limit}`),
  runDetail: (cardId: string, runId: string) =>
    apiClient.get<InsightRunDetail>(`/cards/${cardId}/insight/runs/${runId}`),
  setQuestion: (cardId: string, patch: { title: string; question: string; max_age_s: number }) =>
    apiClient.patch<Card>(`/cards/${cardId}`, {
      title: patch.title, insight_binding: { question: patch.question, max_age_s: patch.max_age_s },
    }),
}
