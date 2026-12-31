import { queryOptions, useQuery } from '@tanstack/react-query'
import { getMetricValue } from '../api/metrics'
import { NO_SCOPE, useBoardScope, type BoardScope } from '../lib/boardScope'
import type { MetricBinding } from '../types/card'

/** One metric read, for `useQuery` or, for several cards at once, `useQueries`. */
export function metricValueOptions(binding: MetricBinding, boardScope: BoardScope, groupSeries = false, stack = false) {
  const scope = binding.ignore_board ? NO_SCOPE : boardScope
  return queryOptions({
    queryKey: ['metric-value', binding.metric_id, binding.window, binding.bucket, binding.group_by ?? null,
      binding.filters ?? null, binding.target ?? null, binding.compare_last_year ?? false, binding.variant ?? null,
      groupSeries, stack, scope],
    queryFn: () => getMetricValue(binding, groupSeries, scope, stack),
    refetchInterval: 15000,
    staleTime: 10000,
  })
}

/** `groupSeries`: one series per group (a line). `stack`: the top groups plus Other per
 *  bucket (a stacked bar). */
export function useMetricValue(binding: MetricBinding, groupSeries = false, stack = false) {
  return useQuery(metricValueOptions(binding, useBoardScope(), groupSeries, stack))
}
