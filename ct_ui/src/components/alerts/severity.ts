import type { Alert } from '../../types/alert'

export interface Sev { label: string; fg: string; bg: string }

/** Severities in the words and colours the boards use. */
export const SEV: Record<Alert['sev'], Sev> = {
  high: { label: 'Red', fg: 'var(--on-neg-soft)', bg: 'var(--neg-soft)' },
  med: { label: 'Amber', fg: 'var(--on-warn-soft)', bg: 'var(--warn-soft)' },
  low: { label: 'Info', fg: 'var(--text-soft)', bg: 'var(--gray-100)' },
}

export function sevOf(sev: string): Sev {
  return SEV[sev as keyof typeof SEV] ?? SEV.low
}
