export type YfmtToken = 'usdK' | 'divK1' | 'plainK'

const FORMATTERS: Record<YfmtToken, (v: number) => string> = {
  usdK: (v) => `$${v}K`,
  divK1: (v) => `${(v / 1000).toFixed(1)}K`,
  plainK: (v) => `${v}K`,
}

/** Resolve a yfmt string token (from card data) to a number formatter. Unknown/missing → String(). */
export function formatterFor(token?: string): (v: number) => string {
  if (token && token in FORMATTERS) return FORMATTERS[token as YfmtToken]
  return (v) => String(v)
}

/** KPI delta unit suffix: 'pp' for percentage or decimal values, '' for whole-number counts
 *  (an abbreviated count such as 1.26M is still a count). */
export function kpiDeltaSuffix(value: string, unit: string): string {
  return unit === '%' || (value.includes('.') && !/[KM]$/.test(value)) ? 'pp' : ''
}

const KPI = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 })
const KPI_M = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 })
const KPI_K = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 })

/** A KPI's headline number: thousands separated, at most one decimal place. From 100,000
 *  it is shortened instead (126K, 1.26M), so the number never has to shrink to fit. */
export function formatKpiValue(v: number): string {
  const a = Math.abs(v)
  if (a >= 999_500) return `${KPI_M.format(v / 1_000_000)}M`
  if (a >= 100_000) return `${KPI_K.format(v / 1_000)}K`
  return KPI.format(v)
}

/** "10:42" from a warehouse-local ISO time (or HH:MM). It has no zone, so it is read as
 *  written rather than converted; '' when there is no time in it. */
export function clockTime(iso: string | null | undefined): string {
  const m = iso ? /(\d{2}):(\d{2})/.exec(iso) : null
  return m ? `${m[1]}:${m[2]}` : ''
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** "23 Oct" for a board Date (YYYY-MM-DD), read as written. */
export function shortDay(iso: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso)
  return m ? `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]}` : iso
}
