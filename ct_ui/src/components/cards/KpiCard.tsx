import { Sparkline } from '../charts/Sparkline'
import { formatKpiValue, kpiDeltaSuffix } from '../../lib/format'
import { KpiFoot } from './KpiFoot'
import { KpiValueCard } from './KpiValueCard'
import type { KpiData } from '../../types/card'

/** Headline size: a long number steps down rather than running out of the card. */
function valueSize(text: string): number {
  if (text.length > 14) return 24
  if (text.length > 10) return 28
  return 34
}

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
  const color = isGood ? 'var(--pos)' : 'var(--neg)'
  const valueColor = data.rag === 'red' ? 'var(--neg)' : data.rag === 'amber' ? 'var(--warn)'
    : data.rag === 'green' ? 'var(--pos)' : undefined
  const size = valueSize(`${data.value}${data.unit ?? ''}`)
  const against = hasTarget ? `vs ${(data.targetLabel ?? 'target').toLowerCase()}` : data.deltaLabel
  return (
    // The metric's name is the card's title already; it stays as the tooltip.
    <div title={data.foot || undefined}
      style={{ display: 'flex', flexDirection: 'column', height: '100%', justifyContent: 'space-between', gap: 12, minWidth: 0 }}>
      {/* Wraps: in a narrow card the change drops under the number instead of spilling out. */}
      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'baseline', columnGap: 10, rowGap: 6, minWidth: 0 }}>
        <div className="tnum" data-rag={data.rag ?? undefined}
          style={{ fontSize: size, fontWeight: 700, letterSpacing: '-0.02em', lineHeight: 1, color: valueColor,
            minWidth: 0, maxWidth: '100%', overflowWrap: 'anywhere' }}>
          {data.value}
          <span style={{ fontSize: Math.round(size * 0.53), fontWeight: 600, color: 'var(--text-soft)', marginLeft: 2 }}>{data.unit}</span>
        </div>
        <span className="tnum" data-testid="kpi-badge" data-good={isGood}
          style={{ fontSize: 13, fontWeight: 600, color, whiteSpace: 'nowrap' }}>
          {up ? '▲' : '▼'} {hasTarget ? varianceText(data) : `${formatKpiValue(Math.abs(data.delta))}${kpiDeltaSuffix(data.value, data.unit)}`}
        </span>
      </div>
      <div style={{ marginLeft: -2, minWidth: 0 }}>
        <Sparkline values={data.spark} w={220} h={40} color="var(--gray-400)" fill={false} dot={valueColor ?? color}
          fluid overlay={hasTarget ? data.targetSpark : null} />
      </div>
      <KpiFoot left={against} title={data.targetNote ? `${against}. ${data.targetNote}` : against}
        asOf={data.asOf} stale={data.stale} />
    </div>
  )
}
