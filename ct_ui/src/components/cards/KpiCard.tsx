import { Sparkline } from '../charts/Sparkline'
import { kpiChange } from '../../lib/kpiChange'
import { RagPill } from '../ui/Pill'
import { KpiFoot } from './KpiFoot'
import { KpiValueCard } from './KpiValueCard'
import type { KpiData } from '../../types/card'

/** The number, then one line saying how it changed and against what, then its trend. A red
 *  or amber one tints the whole card (cards.css), and says so in words. */
export function KpiCard({ data }: { data: KpiData }) {
  if (data.variant === 'value') return <KpiValueCard data={data} />
  const { hasTarget, isGood, isZero, tone, text } = kpiChange(data)
  const against = hasTarget ? `vs ${(data.targetLabel ?? 'target').toLowerCase()}` : data.deltaLabel
  return (
    // The metric's name is the card's title already; it stays as the tooltip.
    <div className="kpi" data-rag={data.rag ?? undefined} title={data.foot || undefined}>
      <div className="kpi-top">
        <div className="kpi-number tnum">
          {data.value}<span className="kpi-unit" data-unit={data.unit}>{data.unit}</span>
        </div>
        {data.rag && <RagPill rag={data.rag} />}
      </div>
      <KpiFoot title={data.targetNote ? `${against}. ${data.targetNote}` : against} asOf={data.asOf} stale={data.stale}
        left={(
          <>
            <strong data-testid="kpi-badge" data-good={isGood} className="kpi-change tnum"
              style={{ color: isZero && !hasTarget ? 'var(--text-soft)' : `var(--${tone})` }}>{text}</strong>{' '}
            <span>{against}</span>
          </>
        )} />
      <Sparkline values={data.spark} w={220} h={40} fill={false} strokeW={2.5} fluid
        overlay={hasTarget ? data.targetSpark : null} />
    </div>
  )
}
