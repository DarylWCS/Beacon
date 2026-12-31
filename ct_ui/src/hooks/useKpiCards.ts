import { useQueries } from '@tanstack/react-query'
import { metricValueOptions } from './useMetricValue'
import { cardQueryOptions } from './useCardQuery'
import { metricValueToKpi } from '../lib/metricCard'
import type { BoardScope } from '../lib/boardScope'
import type { Card, KpiData } from '../types/card'

export interface KpiReading { card: Card; data?: KpiData; loading: boolean; failed: boolean }

/** The KPI cards among `cards` with their values, read as the cards themselves read them
 *  (CardBody): the same queries, so the figures match the board and are fetched once. */
export function useKpiCards(cards: Card[], scope: BoardScope): KpiReading[] {
  const kpis = cards.filter((c) => c.type === 'kpi')
  // a stored query wins over a metric
  const byQuery = kpis.filter((c) => c.query_binding)
  const byMetric = kpis.filter((c) => !c.query_binding && c.metric_binding)
  const queried = useQueries({ queries: byQuery.map((c) => cardQueryOptions(c.id, c.query_binding!, scope)) })
  const measured = useQueries({ queries: byMetric.map((c) => metricValueOptions(c.metric_binding!, scope)) })

  return kpis.map((card) => {
    if (card.query_binding) {
      const q = queried[byQuery.indexOf(card)]
      return { card, data: q.data as KpiData | undefined, loading: q.isLoading, failed: q.isError && !q.data }
    }
    const b = card.metric_binding
    if (b) {
      const q = measured[byMetric.indexOf(card)]
      return { card, data: q.data && metricValueToKpi(q.data, b.good, b), loading: q.isLoading, failed: q.isError && !q.data }
    }
    return { card, data: card.data as KpiData, loading: false, failed: false }
  })
}
