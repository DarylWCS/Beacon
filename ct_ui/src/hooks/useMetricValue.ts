import { useQuery } from '@tanstack/react-query'
import { getMetricValue } from '../api/metrics'
import { useBoardScope } from '../lib/boardScope'
import type { MetricBinding } from '../types/card'

export function useMetricValue(binding: MetricBinding, groupSeries = false) {
  const scope = useBoardScope(binding.ignore_board)
  return useQuery({
    queryKey: ['metric-value', binding.metric_id, binding.window, binding.bucket, binding.group_by ?? null,
      binding.filters ?? null, binding.target ?? null, groupSeries, scope],
    queryFn: () => getMetricValue(binding, groupSeries, scope),
    refetchInterval: 15000,
    staleTime: 10000,
  })
}
