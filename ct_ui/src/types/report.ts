/** A stored report: a parameterised query shown on a table card (ct_api/app/reports). */
export type ReportParamType = 'text' | 'number' | 'date' | 'date_range' | 'select'
export type ColumnFormat = 'text' | 'integer' | 'decimal' | 'percent' | 'date' | 'datetime'

/** A date range: a preset name, or inclusive from/to dates (YYYY-MM-DD). */
export type DateRangeValue = string | { from: string; to: string }
export type ParamValue = string | number | DateRangeValue | null

export interface ReportParam {
  name: string
  label: string
  type: ReportParamType
  required: boolean
  default: ParamValue
  /** Output column it filters; absent when the SQL uses it as a placeholder. */
  column: string | null
  options: string[] | null
  options_sql: string | null
  help: string | null
}

export interface ReportColumn { k: string; label: string; format: ColumnFormat; align: 'left' | 'right' }
export interface ReportSort { column: string; dir: 'asc' | 'desc' }

export interface Report {
  id: string
  name: string
  description: string
  category: string
  params: ReportParam[]
  columns: ReportColumn[]
  default_sort: ReportSort | null
  row_limit: number
  visibility: 'system' | 'shared' | 'private'
  owner: string | null
}

export interface ReportRun {
  columns: ReportColumn[]
  rows: unknown[][]
  offset: number
  limit: number
  has_more: boolean
  elapsed_ms: number
  /** The criteria as applied, ready to show. */
  applied: Record<string, unknown>
}

export const DATE_PRESETS: { value: string; label: string }[] = [
  { value: 'today', label: 'Today' },
  { value: 'yesterday', label: 'Yesterday' },
  { value: 'last_7_days', label: 'Last 7 days' },
  { value: 'last_30_days', label: 'Last 30 days' },
  { value: 'this_week', label: 'This week' },
  { value: 'last_week', label: 'Last week' },
  { value: 'this_month', label: 'This month' },
  { value: 'last_month', label: 'Last month' },
]
