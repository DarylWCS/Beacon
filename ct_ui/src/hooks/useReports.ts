import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { listReports, runReport } from '../api/reports'
import { atlasApi } from '../api/atlas'
import type { Card, ReportBinding } from '../types/card'
import type { ParamValue, ReportSort } from '../types/report'

export function useReports() {
  return useQuery({ queryKey: ['reports'], queryFn: listReports, staleTime: 60_000 })
}

/** Pages of a report for the given criteria; "load more" fetches the next page. */
/** `exception`: the card's RAG column and breached / all, for an exception table. */
export function useReportRun(reportId: string, params: Record<string, ParamValue>, sort: ReportSort | null,
  asOf: string | null = null, exception: { rag_column: string; only: 'breached' | 'all' } | null = null) {
  return useInfiniteQuery({
    queryKey: ['report-run', reportId, params, sort, asOf, exception],
    queryFn: ({ pageParam }) => runReport(reportId, { params, sort, offset: pageParam,
      ...(asOf ? { as_of: asOf } : {}), ...(exception ?? {}) }),
    initialPageParam: 0,
    getNextPageParam: (last) => (last.has_more ? last.offset + last.limit : undefined),
    // Reports are not live tiles; refresh every five minutes like a query card.
    refetchInterval: 300_000,
    staleTime: 60_000,
  })
}

export function useBindReport() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ cardId, title, binding, span }: { cardId: string; title: string; binding: ReportBinding; span?: Card['span'] }) =>
      atlasApi.bindReport(cardId, { title, binding, span }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['boards'] }) },
  })
}

export function useUnbindReport() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (cardId: string) => atlasApi.unbindReport(cardId),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['boards'] }) },
  })
}
