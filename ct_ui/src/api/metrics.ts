import { apiClient } from '../lib/api'
import type { MetricBinding, MetricValue } from '../types/card'

export function getMetricValue(b: MetricBinding): Promise<MetricValue> {
  const q = `metric=${encodeURIComponent(b.metric_id)}&window=${encodeURIComponent(b.window)}&bucket=${encodeURIComponent(b.bucket)}`
  return apiClient.get<MetricValue>(`/values?${q}`)
}
