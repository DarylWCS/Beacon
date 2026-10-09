import { useQuery } from '@tanstack/react-query'
import { getMetricValue } from '../api/metrics'
import type { MetricBinding } from '../types/card'

export function useMetricValue(binding: MetricBinding, groupSeries = false) {
  return useQuery({
    queryKey: ['metric-value', binding.metric_id, binding.window, binding.bucket, binding.group_by ?? null,
      binding.filters ?? null, groupSeries],
    queryFn: () => getMetricValue(binding, groupSeries),
    refetchInterval: 15000,
    staleTime: 10000,
  })
}
