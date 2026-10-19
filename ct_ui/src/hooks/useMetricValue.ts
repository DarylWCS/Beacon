import { useQuery } from '@tanstack/react-query'
import { getMetricValue } from '../api/metrics'
import { useBoardScope } from '../lib/boardScope'
import type { MetricBinding } from '../types/card'

/** `groupSeries`: one series per group (a line). `stack`: the top groups plus Other per
 *  bucket (a stacked bar). */
export function useMetricValue(binding: MetricBinding, groupSeries = false, stack = false) {
  const scope = useBoardScope(binding.ignore_board)
  return useQuery({
    queryKey: ['metric-value', binding.metric_id, binding.window, binding.bucket, binding.group_by ?? null,
      binding.filters ?? null, binding.target ?? null, binding.compare_last_year ?? false, binding.variant ?? null,
      groupSeries, stack, scope],
    queryFn: () => getMetricValue(binding, groupSeries, scope, stack),
    refetchInterval: 15000,
    staleTime: 10000,
  })
}
