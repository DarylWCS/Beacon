import { apiClient } from '../lib/api'
import type { MetricBinding, MetricValue } from '../types/card'

export function getMetricValue(b: MetricBinding): Promise<MetricValue> {
  let q = `metric=${encodeURIComponent(b.metric_id)}&window=${encodeURIComponent(b.window)}&bucket=${encodeURIComponent(b.bucket)}`
  if (b.group_by) q += `&group_by=${encodeURIComponent(b.group_by)}`
  return apiClient.get<MetricValue>(`/values?${q}`)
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
