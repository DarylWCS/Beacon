import { Sparkline } from '../charts/Sparkline'
import { formatKpiValue, kpiDeltaSuffix } from '../../lib/format'
import { Pill, RAG_TONE, RagPill } from '../ui/Pill'
import { KpiFoot } from './KpiFoot'
import { KpiValueCard } from './KpiValueCard'
import type { KpiData } from '../../types/card'

/** The badge with a target: the variance as a percentage, or in points for a value that is
 *  itself a percentage. */
function varianceText(data: KpiData): string {
  const v = data.variance ?? 0
  if (data.unit !== '%' && data.variancePct != null) return `${formatKpiValue(Math.abs(data.variancePct))}%`
  return `${formatKpiValue(Math.abs(v))}${data.unit === '%' ? 'pp' : ''}`
}

export function KpiCard({ data }: { data: KpiData }) {
  if (data.variant === 'value') return <KpiValueCard data={data} />
  const hasTarget = data.target != null && data.variance != null
  const up = hasTarget ? (data.variance ?? 0) >= 0 : data.delta >= 0
  const isGood = (data.good === 'up' && up) || (data.good === 'down' && !up)
  // Against a target the change is the gap, and carries the threshold's status when there is
  // one. Without a target the status is about the value, so it gets its own pill.
  const tone = hasTarget && data.rag ? RAG_TONE[data.rag] : isGood ? 'pos' : 'neg'
  const against = hasTarget ? `vs ${(data.targetLabel ?? 'target').toLowerCase()}` : data.deltaLabel
  return (
    // The metric's name is the card's title already; it stays as the tooltip.
    <div className="kpi" title={data.foot || undefined}>
      <div className="kpi-top">
        <div className="kpi-number tnum" data-rag={data.rag ?? undefined}>
          {data.value}<span className="kpi-unit">{data.unit}</span>
        </div>
        {data.rag && !hasTarget && <RagPill rag={data.rag} />}
        <span data-testid="kpi-badge" data-good={isGood} className="tnum">
          <Pill tone={tone}>
            {up ? '▲' : '▼'} {hasTarget ? varianceText(data) : `${formatKpiValue(Math.abs(data.delta))}${kpiDeltaSuffix(data.value, data.unit)}`}
          </Pill>
        </span>
      </div>
      <Sparkline values={data.spark} w={220} h={48} fill={false} strokeW={2.5} fluid
        overlay={hasTarget ? data.targetSpark : null} />
      <KpiFoot left={against} title={data.targetNote ? `${against}. ${data.targetNote}` : against}
        asOf={data.asOf} stale={data.stale} />
    </div>
  )
}
