import { useQuery } from '@tanstack/react-query'
import { TableCard } from './TableCard'
import { apiClient } from '../../lib/api'
import { queryResultToTable, type QueryResult } from '../../lib/queryCard'
import type { QueryBinding } from '../../types/card'

/**
 * A table card backed by a stored query.
 *
 * Mirrors KpiCardLive. The card id rather than the SQL is the query key: the server
 * owns the statement, re-validates it on every read, and may refuse one that has since
 * become unsafe.
 */
export function TableCardLive({ cardId, binding }: { cardId: string; binding: QueryBinding }) {
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ['card-query', cardId],
    queryFn: () => apiClient.get<QueryResult>(`/cards/${cardId}/query`),
    refetchInterval: (binding.refresh_s ?? 300) * 1000,
    staleTime: ((binding.refresh_s ?? 300) * 1000) / 2,
  })

  if (isLoading) {
    return <div data-testid="table-loading" style={{ height: '100%', display: 'flex',
      alignItems: 'center', justifyContent: 'center', color: 'var(--text-faint)' }}>Loading…</div>
  }
  if (isError || !data) {
    return <div data-testid="table-error" style={{ height: '100%', display: 'flex',
      alignItems: 'center', justifyContent: 'center', color: 'var(--neg)', fontSize: 12,
      textAlign: 'center', padding: '0 16px' }}>
      {(error as Error)?.message ?? 'Unavailable'}
    </div>
  }
  return <TableCard data={queryResultToTable(data)} />
}
