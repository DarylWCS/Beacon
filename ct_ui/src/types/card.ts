import type { ParamValue, ReportSort } from './report'

export type CardType = 'kpi' | 'line' | 'bar' | 'donut' | 'table' | 'form'
  | 'bullet' | 'heatmap' | 'stacked_bar' | 'waterfall' | 'insight'

export type Rag = 'red' | 'amber' | 'green'
export interface KpiData {
  value: string; unit: string; delta: number; deltaLabel: string
  spark: number[]; good: 'up' | 'down'; foot: string
  /** Threshold colour for the value, from the metric's thresholds. */
  rag?: Rag | null
  /** With a target the badge shows the variance to it, not the change. */
  target?: number | null
  variance?: number | null
  variancePct?: number | null
  /** "Budget picks", "Target": the footer reads "vs <targetLabel>". */
  targetLabel?: string | null
  /** A target was asked for but could not be read (e.g. no budget keyed): why. */
  targetNote?: string | null
  /** The target per bucket, drawn dashed under the sparkline; null where none is keyed. */
  targetSpark?: (number | null)[] | null
  /** 'trend' is the tile (sparkline + badge); 'value' the progress card. Default 'trend'. */
  variant?: 'trend' | 'value'
  /** Value card: the big number as value ÷ target in percent (default) or the value. */
  show?: 'value' | 'percent'
  /** Value card: the value as a number (`value` is formatted text). */
  raw?: number | null
  /** Value card: the whole period's plan when `target` is the plan so far. */
  targetFull?: number | null
  /** When the value was read, warehouse-local (HH:MM or ISO): the right of the footer. */
  asOf?: string | null
  /** A measure behind it has missed two refreshes: the footer time says so. */
  stale?: boolean
}
export interface SeriesItem {
  /** A null is a gap (e.g. a day with no budget keyed): the line breaks there. */
  name: string; values: (number | null)[]; accent?: boolean; dashed?: boolean; color?: string
  /** target: dashed grey; previous: last year, light grey. */
  role?: 'actual' | 'target' | 'previous'
}
export interface LineData {
  labels: (string | number)[]; series: SeriesItem[]; yfmt?: string; sparse?: boolean
  /** Fuller labels for the hover tooltip; the axis labels otherwise. */
  tipLabels?: string[]
  /** The last point is the period in progress: a hollow circle, labelled "so far". */
  partialLast?: boolean
}
export interface BarData {
  labels: string[]; values: number[]; yfmt?: string; accent?: number
  /** Drawn across with full labels. Absent on cards saved before it existed: vertical. */
  horizontal?: boolean
  sort?: 'desc' | 'asc' | 'none'
  /** One dashed line across every bar. */
  target?: number | null
  rag?: (Rag | null)[]
}
export interface BulletRow {
  label: string; value: number; target?: number | null
  /** Band boundaries low to high, e.g. [80, 95] gives three bands. 0 to 2 entries. */
  bands?: number[]
  rag?: Rag | null
}
export interface BulletData {
  rows: BulletRow[]; unit: string; yfmt?: string
  /** Shared scale for every row. Default: 1.1 x the largest value or target. */
  max?: number
  lowerIsBetter?: boolean
}
export interface DonutSegment { name: string; value: number }
export interface DonutData { segments: DonutSegment[] }
export interface TableCol {
  k: string; label: string; align?: 'left' | 'right'; mono?: boolean; type?: 'pill' | 'spark' | 'rag'
  /** A spark column drawn as a line (default) or one bar per point. */
  spark_style?: 'line' | 'bar' | null
}
export interface TableData {
  cols: TableCol[]; rows: Record<string, unknown>[]
  /** An exception table: 'breached' shows only red and amber rows; hiddenCount the rest. */
  only?: 'breached' | 'all'
  hiddenCount?: number
}
export interface HeatmapData {
  rows: string[]            // y labels, e.g. "06:00" .. "22:00"
  cols: string[]            // x labels, e.g. "Mon 12" .. "Sun 18"
  values: (number | null)[][]  // values[rowIdx][colIdx]; null = no data, drawn hatched
  unit: string; yfmt?: string
  target?: number | null    // cells at or above target get a dark border
  lowerIsBetter?: boolean
}
export interface StackedBarData {
  labels: string[]
  /** Segments bottom to top; "Other" (other: true) is drawn grey. */
  series: { name: string; values: number[]; color?: string; other?: boolean }[]
  unit: string; yfmt?: string
  horizontal?: boolean
}
export type FormFieldType = 'text' | 'number' | 'date' | 'textarea' | 'select' | 'segment'
export interface FormField { k: string; label: string; type: FormFieldType; placeholder?: string; req?: boolean; options?: string[] }
export interface FormData { submitLabel: string; fields: FormField[] }

export type CardData = KpiData | LineData | BarData | DonutData | TableData | FormData | BulletData
  | HeatmapData | StackedBarData | WaterfallData | InsightResult | Record<string, never>

// ----------------------------------------------------------------- AI question cards
// ct_api app/schemas/atlas.py (Insight*); docs/superpowers/specs/2026-10-17-beacon-ai-question-card-design.md

export type InsightStep =
  | { id: string; kind: 'metric'; purpose: string; metric_id: string; window: string; bucket: string
      group_by?: string; filters?: Record<string, string>; target?: TargetSource; good?: 'up' | 'down' }
  | { id: string; kind: 'sql'; purpose: string; sql: string }

export interface InsightPlan {
  version: number
  planned_at: string
  notes?: string | null
  steps: InsightStep[]
}

export interface InsightBinding {
  question: string
  /** 0 = manual refresh only; otherwise at least 300. */
  max_age_s: number
  plan?: InsightPlan | null
  plan_status: 'none' | 'ok' | 'failed'
  plan_error?: string | null
  /** Tenant-local day of the board's own re-plan after a failed plan. */
  auto_replan_on?: string | null
  /** Made by the assistant: the card plans itself the first time it is shown. */
  auto_plan?: boolean
}

export type InsightStatus = 'red' | 'amber' | 'green' | 'unknown'
export interface InsightFigure { label: string; value: string; unit?: string | null; verified: boolean }
export interface InsightEvidence { step: string; rows?: number[] | null }
export interface InsightFinding { text: string; figures: InsightFigure[]; evidence: InsightEvidence[] }
export interface InsightRisk { text: string; severity: 'high' | 'medium' | 'low'; evidence: InsightEvidence[] }
export interface InsightChecked { step: string; label: string; rows: number; ms: number; error?: string | null }

export interface InsightResult {
  status: InsightStatus
  headline: string
  findings: InsightFinding[]
  risks: InsightRisk[]
  checked: InsightChecked[]
  as_of?: string | null
  computed_at?: string | null
  run_ms?: number | null
  usage?: Record<string, number> | null
  /** Why the status differs from the analyst's (the server sets it from the data). */
  status_note?: string | null
  scope_key?: string | null
  run_id?: string | null
  /** Served from the cache while another run was going. */
  stale?: boolean
  /** The tenant's daily allowance is used: this is the last answer, not a new one. */
  cap_note?: string | null
}

/** One step of a run, as GET /cards/{id}/insight/runs/{run_id} returns it. */
export interface InsightStepResult {
  id: string
  kind: 'metric' | 'sql'
  purpose: string
  columns: string[]
  rows: Record<string, string>[]
  row_count: number
  ms: number
  error?: string | null
  sql?: string
  binding?: Record<string, unknown>
}

export interface InsightRunDetail {
  id: string
  kind: 'plan' | 'run'
  status: string
  started_at: string
  step_results: InsightStepResult[]
  result?: InsightResult | null
  error?: string | null
}
export interface WaterfallData {
  /** delta: floats from the running total; total: from zero. */
  steps: { name: string; value: number; kind: 'delta' | 'total' }[]
  unit: string; yfmt?: string
}

export interface MetricBinding {
  metric_id: string; window: string; bucket: string; good?: 'up' | 'down'; group_by?: string
  /** Breakdown -> value: the card shows the metric for these values only. */
  filters?: Record<string, string> | null
  /** The card ignores its board's variables. */
  ignore_board?: boolean
  /** What the card is measured against: the KPI badge, a target line, a bullet tick. */
  target?: TargetSource | null
  /** A bar card: across and sorted. Absent on cards saved before: vertical, unsorted. */
  horizontal?: boolean
  sort?: 'desc' | 'asc' | 'none'
  /** A line also draws the same window a year earlier. */
  compare_last_year?: boolean
  /** A kpi card's style: 'value' is the progress card (KPI value card spec). */
  variant?: 'trend' | 'value' | null
  show?: 'value' | 'percent' | null
}

export type TargetSource =
  | { kind: 'metric'; metric_id: string }   // a budget or plan metric, read the same way as the card
  | { kind: 'threshold' }                  // the number in the metric's green rule
  | { kind: 'value'; value: number }       // a fixed number

/** The binding's target as GET /values' `target` parameter (ct_api target_param). */
export function targetParam(t: TargetSource | null | undefined): string | null {
  if (!t) return null
  if (t.kind === 'metric') return `metric:${t.metric_id}`
  if (t.kind === 'value') return `value:${t.value}`
  return 'threshold'
}

/** How a chart reads a stored-query result; every field optional (server convention otherwise). */
export interface QueryShape {
  label?: string; values?: string[]; previous?: string
  unit?: string; good?: 'up' | 'down'; delta_label?: string; foot?: string; yfmt?: string
  target?: string; target_value?: number; sort?: 'desc' | 'asc' | 'none'; horizontal?: boolean
  bands?: number[]; column?: string; rag?: string
  variant?: 'trend' | 'value' | null
  show?: 'value' | 'percent' | null
}
/** A stored, server-validated ClickHouse query behind a card of any type. */
export interface QueryBinding {
  sql: string; columns?: TableCol[]; shape?: QueryShape; refresh_s?: number
  /** A table with shape.rag: 'breached' shows only red and amber rows. */
  only?: 'breached' | 'all' | null
}
export interface MetricValue {
  metric: string; display_name: string; unit: string
  value?: number | null; delta?: number; delta_label?: string; spark?: number[]
  bucket_labels?: string[]
  groups?: { labels: string[]; values: number[]; rag?: (Rag | null)[]; target?: (number | null)[] }
  /** One series per group: a line card with a group_by, or a stacked bar ("Other" last). */
  series?: { name: string; values: number[]; other?: boolean }[]
  /** Whether each bucket had any rows, beside spark (a gap is not a zero). */
  has_data?: boolean[]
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
  /** compare=last_year: the same window a year earlier, aligned to spark. */
  series_ly?: number[]
  /** With a target on the binding (all absent without one). */
  target?: number | null
  /** null where the target has no rows (a gap), 0 where it is a real zero. */
  target_series?: (number | null)[] | null
  target_label?: string | null
  /** Why there is no target, when one was asked for and could not be read. */
  target_note?: string | null
  variance?: number | null
  variance_pct?: number | null
  /** Bullet bands: the red and amber rule numbers, low to high. */
  bands?: number[]
  /** elapsed_target: the whole period's plan, and the share of today's shift gone. */
  target_full?: number | null
  elapsed_share?: number | null
  /** rag_basis=percent_of_target: value ÷ target × 100. */
  pct_of_target?: number | null
}

/** A stored report behind a table card. `params` are the card's default criteria. */
export interface ReportBinding {
  report_id: string
  params: Record<string, ParamValue>
  sort?: ReportSort | null
  /** An exception table: the column holding red / amber / green, and breached-only. */
  rag_column?: string | null
  only?: 'breached' | 'all' | null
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
  insight_binding?: InsightBinding | null
  /** set client-side when the assistant just added the card → plays card-land + AI badge once */
  _new?: boolean
}
