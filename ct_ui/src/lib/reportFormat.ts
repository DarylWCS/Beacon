import type { ColumnFormat, DateRangeValue, ParamValue, ReportParam } from '../types/report'
import { DATE_PRESETS } from '../types/report'

const INT = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 })
const DEC = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 })

/** A report cell as text for its column's format. Cells arrive JSON-safe from the API:
 *  numbers as numbers, dates as "YYYY-MM-DD" and date-times as "YYYY-MM-DD HH:MM:SS". */
export function formatCell(value: unknown, format: ColumnFormat): string {
  if (value === null || value === undefined || value === '') return ''
  if (format === 'spark') return ''           // drawn, not written: see SparkCell
  switch (format) {
    case 'integer': return typeof value === 'number' ? INT.format(value) : String(value)
    case 'decimal': return typeof value === 'number' ? DEC.format(value) : String(value)
    case 'percent': return typeof value === 'number' ? `${DEC.format(value)}%` : String(value)
    case 'datetime': return String(value).slice(0, 16)          // drop the seconds
    default: return String(value).trim()                         // CHAR columns arrive padded
  }
}

export function isEmptyValue(v: ParamValue | undefined): boolean {
  return v === null || v === undefined || v === '' || (typeof v === 'object' && (!v.from || !v.to))
}

export function describeValue(p: ReportParam, v: ParamValue | undefined): string {
  if (isEmptyValue(v)) return 'All'
  if (p.type === 'date_range') {
    const r = v as DateRangeValue
    if (typeof r === 'string') return DATE_PRESETS.find((d) => d.value === r)?.label ?? r
    return r.from === r.to ? r.from : `${r.from} – ${r.to}`
  }
  return String(v)
}

/** The value a criterion starts at on a card: the card's saved value, else the report's default. */
export function initialValues(params: ReportParam[], saved: Record<string, ParamValue> | undefined) {
  const out: Record<string, ParamValue> = {}
  for (const p of params) {
    const v = saved && p.name in saved ? saved[p.name] : p.default
    if (!isEmptyValue(v)) out[p.name] = v
  }
  return out
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** A sparkline cell's tooltip: each point with the date its bucket starts, the last one
 *  marked "so far" (the window ends with the bucket in progress). */
export function sparkTitle(values: number[], starts: string[] | undefined): string {
  if (!values.length) return ''
  return values.map((v, i) => {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(starts?.[i] ?? '')
    const when = m ? `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]}` : `#${i + 1}`
    return `${when}: ${DEC.format(v)}${i === values.length - 1 ? ' (so far)' : ''}`
  }).join('\n')
}
