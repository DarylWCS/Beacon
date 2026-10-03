export interface WindowOption { label: string; window: string; bucket: string }

export const WINDOW_PRESETS: WindowOption[] = [
  { label: 'Last 24h · hourly', window: '24h', bucket: '1h' },
  { label: 'Last 48h · hourly', window: '48h', bucket: '1h' },
  { label: 'Last 7d · daily', window: '7d', bucket: '1d' },
  { label: 'Last 30d · daily', window: '30d', bucket: '1d' },
  { label: 'Last 12 weeks · weekly', window: '12w', bucket: '1w' },
  { label: 'Last 12 months · monthly', window: '12M', bucket: '1M' },
]

const DETAIL_SECONDS: Record<string, number> = { '1m': 60, '15m': 900, '1h': 3600, '1d': 86400 }

/** A card bucket must be a whole number of the metric's detail level; weekly and
 *  monthly buckets always are. Unknown detail level (older API): anything goes. */
export function bucketFitsDetail(bucket: string, detailLevel?: string | null): boolean {
  if (!detailLevel || bucket === '1w' || bucket === '1M') return true
  const b = toSeconds(bucket)
  const d = DETAIL_SECONDS[detailLevel]
  return b !== null && d !== undefined && b % d === 0
}

const UNIT_SECONDS: Record<string, number> = { m: 60, h: 3600, d: 86400, w: 604800 }

function toSeconds(s: string): number | null {
  const m = /^(\d+)([mhdw])$/.exec(s.trim())
  if (!m) return null
  return Number(m[1]) * UNIT_SECONDS[m[2]]
}

export function isValidCustomWindow(window: string, bucket: string): boolean {
  // Calendar buckets: a monthly bucket needs a window in months, a weekly one whole weeks.
  if (bucket.trim() === '1M') return /^[1-9]\d*M$/.test(window.trim())
  if (/M$/.test(window.trim())) return false
  if (/^\d+w$/.test(bucket.trim()) && bucket.trim() !== '1w') return false
  const w = toSeconds(window)
  const b = toSeconds(bucket)
  if (w === null || b === null) return false
  if (w <= 0 || b <= 0) return false
  return w % b === 0
}
