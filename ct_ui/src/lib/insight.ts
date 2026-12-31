import { create } from 'zustand'
import type { BoardScope } from './boardScope'
import type { InsightBinding, InsightResult, InsightStatus } from '../types/card'

/** The board values an answer was computed for, exactly as ct_api insight service.scope_key
 *  writes it: `date=<YYYY-MM-DD or empty>` then each set variable `k=v`, sorted by name. */
export function scopeKey(scope: BoardScope): string {
  const parts = [`date=${scope.asOf ?? ''}`]
  for (const k of Object.keys(scope.values).sort()) {
    if (scope.values[k]) parts.push(`${k}=${scope.values[k]}`)
  }
  return parts.join(';')
}

/** An answer is stale once it is older than the card's max_age_s. 0 = refresh by hand only. */
export function isStale(result: InsightResult | null | undefined, binding: Pick<InsightBinding, 'max_age_s'>,
  now: number = Date.now()): boolean {
  if (!result?.computed_at) return true
  if (!binding.max_age_s) return false
  const at = Date.parse(result.computed_at)
  if (Number.isNaN(at)) return true
  return now - at >= binding.max_age_s * 1000
}

/** A result worth drawing: the card's `data` is {} until the first answer. */
export function hasAnswer(data: unknown): data is InsightResult {
  return !!data && typeof data === 'object' && typeof (data as InsightResult).headline === 'string'
    && Array.isArray((data as InsightResult).findings)
}

export const STATUS_WORD: Record<InsightStatus, string> = {
  red: 'Red', amber: 'Amber', green: 'Green', unknown: 'No target',
}

export const STATUS_COLOUR: Record<InsightStatus, string> = {
  red: 'var(--neg)', amber: 'var(--warn)', green: 'var(--pos)', unknown: 'var(--gray-400)',
}

export const SEVERITY_COLOUR = { high: 'var(--neg-bar)', medium: 'var(--warn-bar)', low: 'var(--gray-400)' } as const

export function clockTime(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

/** How long ago an answer was worked out: "just now", "2 min ago", "3 h ago", then the day. */
export function checkedAgo(iso: string | null | undefined, now = Date.now()): string {
  const at = iso ? Date.parse(iso) : NaN
  if (Number.isNaN(at)) return ''
  const min = Math.floor((now - at) / 60_000)
  if (min < 1) return 'just now'
  if (min < 60) return `${min} min ago`
  if (min < 24 * 60) return `${Math.floor(min / 60)} h ago`
  return new Date(at).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })
}

export const REFRESH_CHOICES: { label: string; value: number }[] = [
  { label: '5 min', value: 300 },
  { label: '15 min', value: 900 },
  { label: '1 hour', value: 3600 },
  { label: 'Manual', value: 0 },
]

// ----------------------------------------------------------------- menu requests

/** Refresh and Re-plan are chosen in the card's menu (CardShell) but carried out by the
 *  live card, which owns the stream. A request is a counter the card watches. */
interface InsightRequests {
  requests: Record<string, { kind: 'run' | 'plan'; n: number }>
  request: (cardId: string, kind: 'run' | 'plan') => void
}

export const useInsightRequests = create<InsightRequests>((set) => ({
  requests: {},
  request: (cardId, kind) => set((s) => ({
    requests: { ...s.requests, [cardId]: { kind, n: (s.requests[cardId]?.n ?? 0) + 1 } },
  })),
}))
