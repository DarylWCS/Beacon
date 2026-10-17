import { KpiCard } from './KpiCard'
import { LineCard } from './LineCard'
import { BarCard } from './BarCard'
import { DonutCard } from './DonutCard'
import { TableCard } from './TableCard'
import { BulletCard } from './BulletCard'
import { HeatmapCard } from './HeatmapCard'
import { StackedBarCard } from './StackedBarCard'
import { WaterfallCard } from './WaterfallCard'
import { useState } from 'react'
import { useCardQuery } from '../../hooks/useCardQuery'
import { queryResultToTable, type QueryResult } from '../../lib/queryCard'
import type { CardType, KpiData, LineData, BarData, BulletData, DonutData, HeatmapData, QueryBinding, StackedBarData, TableData, WaterfallData } from '../../types/card'

/**
 * A card of any type backed by a stored query.
 *
 * The server shapes the result for the card type (app/atlas/query_shapes.py), so this is
 * only fetch + route: the same static components draw a query card and a metric card.
 */
export function QueryCardLive({ cardId, type, binding }: { cardId: string; type: CardType; binding: QueryBinding }) {
  // The viewer's breached / all toggle on an exception table; the binding's own is the default.
  const [only, setOnly] = useState<'breached' | 'all' | undefined>(undefined)
  const { data, isLoading, isError, error } = useCardQuery(cardId, binding, only)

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
    case 'heatmap': return <HeatmapCard data={data as HeatmapData} />
    case 'stacked_bar': return <StackedBarCard data={data as StackedBarData} />
    case 'waterfall': return <WaterfallCard data={data as WaterfallData} />
    case 'table': {
      const t = data as TableData
      // An exception table is already shaped by the server; others go through the converter.
      if (t.only) return <TableCard data={t} onToggleOnly={setOnly} />
      return <TableCard data={queryResultToTable(data as QueryResult)} />
    }
    default: return null
  }
}
