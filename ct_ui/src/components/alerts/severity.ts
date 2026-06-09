export interface Sev { label: string; fg: string; bg: string; dot: string }

export const SEV: Record<'high' | 'med' | 'low', Sev> = {
  high: { label: 'High', fg: 'oklch(0.55 0.17 25)', bg: 'var(--neg-soft)', dot: 'var(--neg)' },
  med: { label: 'Medium', fg: 'oklch(0.52 0.13 70)', bg: 'var(--warn-soft)', dot: 'var(--warn)' },
  low: { label: 'Low', fg: 'var(--text-soft)', bg: 'var(--gray-100)', dot: 'var(--gray-400)' },
}

export function sevOf(sev: string): Sev {
  return SEV[sev as keyof typeof SEV] ?? SEV.low
}

/** Stroke color for the trend sparkline in the detail drawer. */
export function sevColor(sev: string): string {
  return sev === 'high' ? 'var(--neg)' : sev === 'med' ? 'var(--warn)' : 'var(--accent)'
}
