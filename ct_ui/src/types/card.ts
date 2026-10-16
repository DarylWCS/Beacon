import type { ParamValue, ReportSort } from './report'

export type CardType = 'kpi' | 'line' | 'bar' | 'donut' | 'table' | 'form'

export type Rag = 'red' | 'amber' | 'green'
export interface KpiData {
  value: string; unit: string; delta: number; deltaLabel: string
  spark: number[]; good: 'up' | 'down'; foot: string
  /** Threshold colour for the value, from the metric's thresholds. */
  rag?: Rag | null
}
export interface SeriesItem { name: string; values: number[]; accent?: boolean; dashed?: boolean; color?: string }
export interface LineData {
  labels: (string | number)[]; series: SeriesItem[]; yfmt?: string; sparse?: boolean
  /** Fuller labels for the hover tooltip; the axis labels otherwise. */
  tipLabels?: string[]
}
export interface BarData { labels: string[]; values: number[]; yfmt?: string; accent?: number }
export interface DonutSegment { name: string; value: number }
export interface DonutData { segments: DonutSegment[] }
export interface TableCol { k: string; label: string; align?: 'left' | 'right'; mono?: boolean; type?: 'pill' | 'spark' }
export interface TableData { cols: TableCol[]; rows: Record<string, unknown>[] }
export type FormFieldType = 'text' | 'number' | 'date' | 'textarea' | 'select' | 'segment'
export interface FormField { k: string; label: string; type: FormFieldType; placeholder?: string; req?: boolean; options?: string[] }
export interface FormData { submitLabel: string; fields: FormField[] }

export type CardData = KpiData | LineData | BarData | DonutData | TableData | FormData

export interface MetricBinding {
  metric_id: string; window: string; bucket: string; good?: 'up' | 'down'; group_by?: string
  /** Breakdown -> value: the card shows the metric for these values only. */
  filters?: Record<string, string> | null
  /** The card ignores its board's variables. */
  ignore_board?: boolean
}

/** How a chart reads a stored-query result; every field optional (server convention otherwise). */
export interface QueryShape {
  label?: string; values?: string[]; previous?: string
  unit?: string; good?: 'up' | 'down'; delta_label?: string; foot?: string; yfmt?: string
}
/** A stored, server-validated ClickHouse query behind a card of any type. */
export interface QueryBinding { sql: string; columns?: TableCol[]; shape?: QueryShape; refresh_s?: number }
export interface MetricValue {
  metric: string; display_name: string; unit: string
  value?: number | null; delta?: number; delta_label?: string; spark?: number[]
  bucket_labels?: string[]
  groups?: { labels: string[]; values: number[]; rag?: (Rag | null)[] }
  /** One series per group: a line card with a group_by. */
  series?: { name: string; values: number[] }[]
  /** The filters applied, keyed by breakdown column. */
  filters?: Record<string, string>
  /** The board variables among them (their names as the board has them). */
  board_filters?: string[]
  /** The last bucket is still in progress (the window includes "now"). */
  partial_last_bucket?: boolean
  /** When the slowest of the metric's measures last refreshed, warehouse-local time. */
  as_of?: string | null
  age_seconds?: number | null
  /** A measure missed two refreshes in a row. */
  stale?: boolean
  rag?: Rag | null
  window?: { start: string; end: string; timezone: string; as_of?: string }
  latest_bucket?: string | null
  value_ly?: number | null
  delta_yoy?: number | null
}

/** A stored report behind a table card. `params` are the card's default criteria. */
export interface ReportBinding {
  report_id: string
  params: Record<string, ParamValue>
  sort?: ReportSort | null
}

export interface Card {
  id: string
  key: string
  type: CardType
  title: string
  subtitle?: string | null
  icon?: string | null
  /** Columns of the 4-column board grid. */
  span: 1 | 2 | 3 | 4
  position: number
  data: CardData
  metric_binding?: MetricBinding | null
  query_binding?: QueryBinding | null
  report_binding?: ReportBinding | null
  /** set client-side when the assistant just added the card → plays card-land + AI badge once */
  _new?: boolean
}
