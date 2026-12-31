import type { Alert } from '../../types/alert'
import type { PillTone } from '../ui/Pill'

/** `color` is the severity as text: the lead figure in an alert. */
export interface Sev { label: string; tone: PillTone; color: string }

export const SEV: Record<Alert['sev'], Sev> = {
  high: { label: 'High', tone: 'neg', color: 'var(--neg)' },
  med: { label: 'Medium', tone: 'warn', color: 'var(--warn)' },
  low: { label: 'Low', tone: 'neutral', color: 'var(--text-body)' },
}

export function sevOf(sev: string): Sev {
  return SEV[sev as keyof typeof SEV] ?? SEV.low
}

/** An alert nobody has read yet that is more than information. */
export function needsDecision(a: Alert): boolean {
  return a.unread && (a.sev === 'high' || a.sev === 'med')
}
