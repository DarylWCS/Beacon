import { useQuery } from '@tanstack/react-query'
import { getMetricValue } from '../api/metrics'
import type { MetricBinding } from '../types/card'

export function useMetricValue(binding: MetricBinding) {
  return useQuery({
    queryKey: ['metric-value', binding.metric_id, binding.window, binding.bucket],
    queryFn: () => getMetricValue(binding),
    refetchInterval: 15000,
    staleTime: 10000,
  })
}
