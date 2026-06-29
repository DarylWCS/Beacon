import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { listMetrics, createMetric, type NewMetric } from '../api/metrics'
import { listAccumulators } from '../api/accumulators'
import { listEventTypes } from '../api/eventTypes'
import { atlasApi } from '../api/atlas'
import type { MetricBinding } from '../types/card'

export function useMetrics() {
  return useQuery({ queryKey: ['metrics'], queryFn: listMetrics })
}
export function useAccumulators() {
  return useQuery({ queryKey: ['accumulators'], queryFn: listAccumulators })
}
export function useEventTypes() {
  return useQuery({ queryKey: ['event-types'], queryFn: listEventTypes })
}
export function useCreateMetric() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (m: NewMetric) => createMetric(m),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['metrics'] }) },
  })
}
export function useBindCard() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ cardId, type, title, binding }: { cardId: string; type?: string; title?: string; binding: MetricBinding }) =>
      atlasApi.bindCard(cardId, { title, type, metric_binding: binding }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['boards'] }) },
  })
}
export function useUnbindCard() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (cardId: string) => atlasApi.unbindCard(cardId),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['boards'] }) },
  })
}
