import { KpiCard } from './KpiCard'
import { KpiCardLive } from './KpiCardLive'
import { LineCard } from './LineCard'
import { LineCardLive } from './LineCardLive'
import { BarCard } from './BarCard'
import { BarCardLive } from './BarCardLive'
import { DonutCard } from './DonutCard'
import { DonutCardLive } from './DonutCardLive'
import { TableCard } from './TableCard'
import { QueryCardLive } from './QueryCardLive'
import { ReportCardLive } from './ReportCardLive'
import { FormCard } from './FormCard'
import { BulletCard } from './BulletCard'
import { BulletCardLive } from './BulletCardLive'
import { HeatmapCard } from './HeatmapCard'
import { HeatmapCardLive } from './HeatmapCardLive'
import { StackedBarCard } from './StackedBarCard'
import { StackedBarCardLive } from './StackedBarCardLive'
import { WaterfallCard } from './WaterfallCard'
import { InsightCardLive } from './InsightCardLive'
import { CardComingSoon } from './CardComingSoon'
import type { Card, KpiData, LineData, BarData, BulletData, DonutData, HeatmapData, StackedBarData, TableData, FormData, WaterfallData } from '../../types/card'

export function CardBody({ card, onOpenChat }: {
  card: Card
  /** An AI question card's "Open in chat" button. */
  onOpenChat?: () => void
}) {
  // An AI question answers itself from its own plan; no other binding applies.
  if (card.type === 'insight') {
    if (!card.insight_binding) return <NoQuestionYet />
    return <InsightCardLive card={card} onOpenChat={onOpenChat} />
  }
  // A stored report is the most specific binding a table card can have.
  if (card.report_binding && card.type === 'table') return <ReportCardLive binding={card.report_binding} />
  // A card bound to a stored query re-runs it on the server, whatever its type. The
  // query wins over a metric binding: it is the more explicit of the two.
  if (card.query_binding && card.type !== 'form') {
    return <QueryCardLive cardId={card.id} type={card.type} binding={card.query_binding} />
  }
  const b = card.metric_binding
  if (b) {
    switch (card.type) {
      case 'kpi': return <KpiCardLive binding={b} />
      case 'line': return <LineCardLive binding={b} />
      case 'bar': return <BarCardLive binding={b} />
      case 'donut': return <DonutCardLive binding={b} />
      case 'bullet': return <BulletCardLive binding={b} />
      case 'heatmap': return <HeatmapCardLive binding={b} />
      case 'stacked_bar': return <StackedBarCardLive binding={b} />
      default: return <CardComingSoon type={card.type} metricId={b.metric_id} />
    }
  }
  switch (card.type) {
    case 'kpi': return <KpiCard data={card.data as KpiData} />
    case 'line': return <LineCard data={card.data as LineData} />
    case 'bar': return <BarCard data={card.data as BarData} />
    case 'donut': return <DonutCard data={card.data as DonutData} />
    case 'bullet': return <BulletCard data={card.data as BulletData} />
    case 'heatmap': return <HeatmapCard data={card.data as HeatmapData} />
    case 'stacked_bar': return <StackedBarCard data={card.data as StackedBarData} />
    case 'waterfall': return <WaterfallCard data={card.data as WaterfallData} />
    case 'table': {
      const data = card.data as TableData
      // A Report card whose picker was closed before a report was chosen.
      if (!data.cols?.length) return <NoReportYet />
      return <TableCard data={data} />
    }
    case 'form': return <FormCard data={card.data as FormData} />
    default: return null
  }
}

function NoQuestionYet() {
  return (
    <div style={{ height: '100%', display: 'grid', placeItems: 'center', textAlign: 'center',
      fontSize: 13, color: 'var(--text-faint)', padding: 12 }}>
      No question yet. Choose Edit question… in the card menu (⋯).
    </div>
  )
}

function NoReportYet() {
  return (
    <div style={{ height: '100%', display: 'grid', placeItems: 'center', textAlign: 'center',
      fontSize: 13, color: 'var(--text-faint)', padding: 12 }}>
      No report yet. Choose Connect to report… in the card menu (⋯).
    </div>
  )
}
