import { apiClient } from '../lib/api'
import type { MetricBinding, MetricValue } from '../types/card'

/** `groupSeries`: with a group_by, one series per group (a line card) instead of totals. */
export function getMetricValue(b: MetricBinding, groupSeries = false): Promise<MetricValue> {
  let q = `metric=${encodeURIComponent(b.metric_id)}&window=${encodeURIComponent(b.window)}&bucket=${encodeURIComponent(b.bucket)}`
  if (b.group_by) q += `&group_by=${encodeURIComponent(b.group_by)}`
  if (b.group_by && groupSeries) q += '&group_series=true'
  for (const [k, v] of Object.entries(b.filters ?? {})) q += `&filter=${encodeURIComponent(`${k}:${v}`)}`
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
}
export interface NewMetric { id: string; display_name: string; formula: string; unit: string }

export function listMetrics(): Promise<MetricSummary[]> {
  return apiClient.get<MetricSummary[]>('/metrics')
}
export function createMetric(body: NewMetric): Promise<MetricSummary> {
  return apiClient.post<MetricSummary>('/metrics', body)
}
