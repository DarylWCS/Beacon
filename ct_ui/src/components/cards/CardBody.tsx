import { KpiCard } from './KpiCard'
import { KpiCardLive } from './KpiCardLive'
import { LineCard } from './LineCard'
import { LineCardLive } from './LineCardLive'
import { BarCard } from './BarCard'
import { BarCardLive } from './BarCardLive'
import { DonutCard } from './DonutCard'
import { DonutCardLive } from './DonutCardLive'
import { TableCard } from './TableCard'
import { TableCardLive } from './TableCardLive'
import { FormCard } from './FormCard'
import { CardComingSoon } from './CardComingSoon'
import type { Card, KpiData, LineData, BarData, DonutData, TableData, FormData } from '../../types/card'

export function CardBody({ card }: { card: Card }) {
  // A table card bound to a stored query re-runs it on the server; this replaces the
  // "coming soon" state that bound table cards used to fall through to.
  if (card.type === 'table' && card.query_binding) {
    return <TableCardLive cardId={card.id} binding={card.query_binding} />
  }
  const b = card.metric_binding
  if (b) {
    switch (card.type) {
      case 'kpi': return <KpiCardLive binding={b} />
      case 'line': return <LineCardLive binding={b} />
      case 'bar': return <BarCardLive binding={b} />
      case 'donut': return <DonutCardLive binding={b} />
      default: return <CardComingSoon type={card.type} metricId={b.metric_id} />
    }
  }
  switch (card.type) {
    case 'kpi': return <KpiCard data={card.data as KpiData} />
    case 'line': return <LineCard data={card.data as LineData} />
    case 'bar': return <BarCard data={card.data as BarData} />
    case 'donut': return <DonutCard data={card.data as DonutData} />
    case 'table': return <TableCard data={card.data as TableData} />
    case 'form': return <FormCard data={card.data as FormData} />
    default: return null
  }
}
