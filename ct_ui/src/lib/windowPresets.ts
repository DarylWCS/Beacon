export interface WindowOption { label: string; window: string; bucket: string }

export const WINDOW_PRESETS: WindowOption[] = [
  { label: 'Last 24h · hourly', window: '24h', bucket: '1h' },
  { label: 'Last 48h · hourly', window: '48h', bucket: '1h' },
  { label: 'Last 7d · daily', window: '7d', bucket: '1d' },
  { label: 'Last 30d · daily', window: '30d', bucket: '1d' },
]

const UNIT_SECONDS: Record<string, number> = { h: 3600, d: 86400 }

function toSeconds(s: string): number | null {
  const m = /^(\d+)([hd])$/.exec(s.trim())
  if (!m) return null
  return Number(m[1]) * UNIT_SECONDS[m[2]]
}

export function isValidCustomWindow(window: string, bucket: string): boolean {
  const w = toSeconds(window)
  const b = toSeconds(bucket)
  if (w === null || b === null) return false
  if (w <= 0 || b <= 0) return false
  return w % b === 0
}
