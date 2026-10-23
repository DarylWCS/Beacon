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

/** KPI delta unit suffix: 'pp' for percentage or decimal values, '' for whole-number counts. */
export function kpiDeltaSuffix(value: string, unit: string): string {
  return unit === '%' || value.includes('.') ? 'pp' : ''
}

const KPI = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 })

/** A KPI's headline number: thousands separated, at most one decimal place. */
export function formatKpiValue(v: number): string {
  return KPI.format(v)
}

/** "10:42" from a warehouse-local ISO time (or HH:MM). It has no zone, so it is read as
 *  written rather than converted; '' when there is no time in it. */
export function clockTime(iso: string | null | undefined): string {
  const m = iso ? /(\d{2}):(\d{2})/.exec(iso) : null
  return m ? `${m[1]}:${m[2]}` : ''
}
