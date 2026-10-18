import { apiClient } from '../lib/api'
import { targetParam, type MetricBinding, type MetricValue } from '../types/card'
import { NO_SCOPE, type BoardScope } from '../lib/boardScope'

/** `groupSeries`: with a group_by, one series per group (a line card) instead of totals.
 *  `scope`: the board's variables; the server applies each only where it fits the card. */
export function getMetricValue(b: MetricBinding, groupSeries = false, scope: BoardScope = NO_SCOPE,
  stack = false): Promise<MetricValue> {
  let q = `metric=${encodeURIComponent(b.metric_id)}&window=${encodeURIComponent(b.window)}&bucket=${encodeURIComponent(b.bucket)}`
  if (b.group_by) q += `&group_by=${encodeURIComponent(b.group_by)}`
  if (b.group_by && groupSeries) q += '&group_series=true'
  if (b.group_by && stack) q += '&stack=true'
  if (b.compare_last_year) q += '&compare=last_year'
  for (const [k, v] of Object.entries(b.filters ?? {})) q += `&filter=${encodeURIComponent(`${k}:${v}`)}`
  if (scope.asOf) q += `&as_of=${encodeURIComponent(scope.asOf)}`
  const target = targetParam(b.target)
  if (target) q += `&target=${encodeURIComponent(target)}`
  for (const [k, v] of Object.entries(scope.values)) q += `&board_filter=${encodeURIComponent(`${k}:${v}`)}`
  // A progress card is judged as a percentage of the plan so far (KPI value card spec).
  if (b.variant === 'value') q += '&rag_basis=percent_of_target&elapsed_target=true'
  return apiClient.get<MetricValue>(`/values?${q}`)
}

/** The values a breakdown of a metric has taken recently, for the filter picker. */
export function getDimensionValues(metricId: string, breakdown: string): Promise<string[]> {
  return apiClient
    .get<{ values: string[] }>(`/values/dimensions?metric=${encodeURIComponent(metricId)}&breakdown=${encodeURIComponent(breakdown)}`)
    .then((r) => r.values)
}

export interface MetricSummary {
  id: string; display_name: string; unit: string; formula: string
  /** Breakdowns every measure in the formula shares (absent from an older API). */
  breakdowns?: string[]
  /** The coarsest detail level among the measures: 1m, 15m, 1h or 1d. */
  detail_level?: string | null
  /** Red / amber / green rules; a KPI card colours its value by them. */
  thresholds?: { red?: string; amber?: string; green?: string } | null
}
export interface NewMetric { id: string; display_name: string; formula: string; unit: string }

export function listMetrics(): Promise<MetricSummary[]> {
  return apiClient.get<MetricSummary[]>('/metrics')
}
export function createMetric(body: NewMetric): Promise<MetricSummary> {
  return apiClient.post<MetricSummary>('/metrics', body)
}
