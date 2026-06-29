import { KpiCard } from './KpiCard'
import { KpiCardLive } from './KpiCardLive'
import { LineCard } from './LineCard'
import { BarCard } from './BarCard'
import { DonutCard } from './DonutCard'
import { TableCard } from './TableCard'
import { FormCard } from './FormCard'
import { CardComingSoon } from './CardComingSoon'
import type { Card, KpiData, LineData, BarData, DonutData, TableData, FormData } from '../../types/card'

export function CardBody({ card }: { card: Card }) {
  if (card.metric_binding && card.type !== 'kpi') {
    return <CardComingSoon type={card.type} metricId={card.metric_binding.metric_id} />
  }
  switch (card.type) {
    case 'kpi':
      return card.metric_binding
        ? <KpiCardLive binding={card.metric_binding} />
        : <KpiCard data={card.data as KpiData} />
    case 'line': return <LineCard data={card.data as LineData} />
    case 'bar': return <BarCard data={card.data as BarData} />
    case 'donut': return <DonutCard data={card.data as DonutData} />
    case 'table': return <TableCard data={card.data as TableData} />
    case 'form': return <FormCard data={card.data as FormData} />
    default: return null
  }
}
