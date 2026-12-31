import { useKpiCards, type KpiReading } from '../../hooks/useKpiCards'
import { scopeOf } from '../../lib/boardScope'
import { kpiChange, kpiNumber } from '../../lib/kpiChange'
import { Sparkline } from '../charts/Sparkline'
import { SidePanel } from '../ui/SidePanel'
import type { Board } from '../../types/board'
import type { KpiData } from '../../types/card'

const MAX_ON_TRACK = 4

function Figure({ title, data, trend = false }: { title: string; data: KpiData; trend?: boolean }) {
  const { value, unit } = kpiNumber(data)
  const change = kpiChange(data)
  // a value card has no change to show: it is a share of today's plan
  const showChange = data.variant !== 'value' && !change.isZero
  return (
    <li>
      <div className="figure-row">
        <span className="figure-title">{title}</span>
        {showChange && (
          <span className="figure-change tnum" style={{ color: `var(--${change.tone})` }}
            title={change.hasTarget ? `vs ${(data.targetLabel ?? 'target').toLowerCase()}` : data.deltaLabel || undefined}>
            {change.text}
          </span>
        )}
        <span className="figure-value tnum">{value}{unit}</span>
      </div>
      {trend && data.variant !== 'value' && data.spark.length > 1 && (
        <Sparkline values={data.spark} w={300} h={56} fluid fill={false} strokeW={2.5} color="var(--data)" />
      )}
    </li>
  )
}

/** Beside the briefing: the KPI cards of the board that was last open, split by status.
 *  Renders nothing for a board without any. */
export function BriefingFigures({ board }: { board: Board }) {
  const kpis = useKpiCards(board.cards, scopeOf(board.variables))
  if (kpis.length === 0) return null

  // a card with no value yet has no status to report
  const read = kpis.filter((k): k is KpiReading & { data: KpiData } => !!k.data?.value && k.data.value !== '–')
  const watch = read.filter((k) => k.data.rag === 'red' || k.data.rag === 'amber')
  const onTrack = read.filter((k) => !watch.includes(k)).slice(0, MAX_ON_TRACK)
  const failed = kpis.filter((k) => k.failed).length
  const loading = kpis.some((k) => k.loading)

  return (
    <SidePanel label="Key figures" className="briefing-side">
      {onTrack.length > 0 && (
        <section aria-label="On track">
          <h2>On track</h2>
          <ul role="list">{onTrack.map((k) => <Figure key={k.card.id} title={k.card.title} data={k.data} />)}</ul>
        </section>
      )}
      {watch.length > 0 && (
        <section aria-label="Watch">
          <h2>Watch</h2>
          <ul role="list">{watch.map((k) => <Figure key={k.card.id} title={k.card.title} data={k.data} trend />)}</ul>
        </section>
      )}
      {loading && <p className="page-note">Loading…</p>}
      {failed > 0 && <p className="page-note">{failed === 1 ? 'One figure is' : `${failed} figures are`} unavailable.</p>}
      {!loading && failed === 0 && read.length === 0 && <p className="page-note">No figures yet.</p>}
    </SidePanel>
  )
}
