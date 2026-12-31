import { queryOptions, useQuery } from '@tanstack/react-query'
import { apiClient } from '../lib/api'
import { useBoardScope, type BoardScope } from '../lib/boardScope'
import type { CardData, QueryBinding } from '../types/card'

function boardQuery(scope: BoardScope, only?: string): string {
  const q = new URLSearchParams()
  if (only) q.set('only', only)
  if (scope.asOf) q.set('as_of', scope.asOf)
  for (const [k, v] of Object.entries(scope.values)) q.append('var', `${k}:${v}`)
  const s = q.toString()
  return s ? `?${s}` : ''
}

/**
 * Re-run a card's stored query on the server.
 *
 * The card id rather than the SQL is the query key: the server owns the statement,
 * re-validates it on every read, and returns the result already shaped for the card's
 * type (KpiData for a kpi, LineData for a line, ...), so the caller renders it with the
 * same static component an unbound card uses. The board's variables go along for the
 * query's {name:Type} placeholders (ct_api board_query_params).
 */
export function cardQueryOptions(cardId: string, binding: QueryBinding, scope: BoardScope, only?: 'breached' | 'all') {
  const refreshMs = (binding.refresh_s ?? 300) * 1000
  return queryOptions({
    queryKey: ['card-query', cardId, scope, only ?? null],
    queryFn: () => apiClient.get<CardData>(`/cards/${cardId}/query${boardQuery(scope, only)}`),
    refetchInterval: refreshMs,
    staleTime: refreshMs / 2,
  })
}

/** `only`: the viewer's breached / all toggle on an exception table; not saved. */
export function useCardQuery(cardId: string, binding: QueryBinding, only?: 'breached' | 'all') {
  return useQuery(cardQueryOptions(cardId, binding, useBoardScope(), only))
}
