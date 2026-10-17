import { KpiCard } from './KpiCard'
import { LineCard } from './LineCard'
import { BarCard } from './BarCard'
import { DonutCard } from './DonutCard'
import { TableCard } from './TableCard'
import { BulletCard } from './BulletCard'
import { useCardQuery } from '../../hooks/useCardQuery'
import { queryResultToTable, type QueryResult } from '../../lib/queryCard'
import type { CardType, KpiData, LineData, BarData, BulletData, DonutData, QueryBinding } from '../../types/card'

/**
 * A card of any type backed by a stored query.
 *
 * The server shapes the result for the card type (app/atlas/query_shapes.py), so this is
 * only fetch + route: the same static components draw a query card and a metric card.
 */
export function QueryCardLive({ cardId, type, binding }: { cardId: string; type: CardType; binding: QueryBinding }) {
  const { data, isLoading, isError, error } = useCardQuery(cardId, binding)

  if (isLoading) {
    return <div data-testid="query-loading" style={{ height: '100%', display: 'flex',
      alignItems: 'center', justifyContent: 'center', color: 'var(--text-faint)' }}>Loading…</div>
  }
  if (isError || !data) {
    return <div data-testid="query-error" style={{ height: '100%', display: 'flex',
      alignItems: 'center', justifyContent: 'center', color: 'var(--neg)', fontSize: 12,
      textAlign: 'center', padding: '0 16px' }}>
      {(error as Error)?.message ?? 'Unavailable'}
    </div>
  }
  switch (type) {
    case 'kpi': return <KpiCard data={data as KpiData} />
    case 'line': return <LineCard data={data as LineData} />
    case 'bar': return <BarCard data={data as BarData} />
    case 'donut': return <DonutCard data={data as DonutData} />
    case 'bullet': return <BulletCard data={data as BulletData} />
    case 'table': return <TableCard data={queryResultToTable(data as QueryResult)} />
    default: return null
  }
}
