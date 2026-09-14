import { useQuery } from '@tanstack/react-query'
import { apiClient } from '../lib/api'
import type { CardData, QueryBinding } from '../types/card'

/**
 * Re-run a card's stored query on the server.
 *
 * The card id rather than the SQL is the query key: the server owns the statement,
 * re-validates it on every read, and returns the result already shaped for the card's
 * type (KpiData for a kpi, LineData for a line, ...), so the caller renders it with the
 * same static component an unbound card uses.
 */
export function useCardQuery(cardId: string, binding: QueryBinding) {
  const refreshMs = (binding.refresh_s ?? 300) * 1000
  return useQuery({
    queryKey: ['card-query', cardId],
    queryFn: () => apiClient.get<CardData>(`/cards/${cardId}/query`),
    refetchInterval: refreshMs,
    staleTime: refreshMs / 2,
  })
}
