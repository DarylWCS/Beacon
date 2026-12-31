import { formatKpiValue } from '../../lib/format'
import { RagPill } from '../ui/Pill'
import { KpiFoot } from './KpiFoot'
import type { KpiData } from '../../types/card'

/** The bar reads to 110% of the target; past that it clips and the number gets ▸, the
 *  same rule as the bullet graph's. */
export const OVER = 1.1

/**
 * The KPI value card: how far through the plan the warehouse is now. One number or
 * percentage in its RAG colour, a 12px bar to value ÷ target (a tick at 100%), and
 * `1,260 of 1,500` underneath. No sparkline and no change badge: a measure that resets
 * every day has no useful trend. The target is the plan so far when the server cut it
 * to the elapsed shift (targetFull is then the whole day's).
 * Spec: docs/superpowers/specs/2026-10-18-beacon-kpi-value-card-design.md.
 */
export function KpiValueCard({ data }: { data: KpiData }) {
  const target = data.target ?? null
  const raw = data.raw ?? null
  const hasTarget = target != null && target !== 0 && raw != null
  const ratio = hasTarget ? raw / target : null
  const pct = ratio != null ? Math.round(ratio * 100) : null
  const over = ratio != null && ratio > OVER
  const showPercent = (data.show ?? 'percent') === 'percent' && hasTarget
  const cut = data.targetFull != null && data.targetFull !== target
  const label = (data.targetLabel ?? 'target').toLowerCase() + (cut ? ' so far' : '')

  return (
    <div data-testid="kpi-value" className="kpi">
      <div className="kpi-top">
        <div className="kpi-number is-status tnum" data-rag={hasTarget ? data.rag ?? undefined : undefined}>
          {showPercent ? pct : data.value}
          <span className="kpi-unit">{showPercent ? '%' : data.unit}</span>
          {over && <span data-testid="kpi-value-over" className="kpi-unit">▸</span>}
        </div>
        {/* only on the headline card, whose number cannot take the status colour */}
        {hasTarget && data.rag && <RagPill rag={data.rag} />}
      </div>
      {hasTarget && (
        <div data-testid="kpi-value-bar" className="kpi-bar">
          <div data-testid="kpi-value-fill" className="kpi-fill" data-rag={data.rag ?? undefined}
            style={{ width: `${(Math.min(Math.max(ratio ?? 0, 0), OVER) / OVER) * 100}%` }} />
          <div data-testid="kpi-value-tick" className="kpi-tick" style={{ left: `calc(${(1 / OVER) * 100}% - 1.5px)` }} />
        </div>
      )}
      {hasTarget ? (
        <KpiFoot asOf={data.asOf} stale={data.stale}
          title={cut ? `The plan so far; ${formatKpiValue(data.targetFull!)} for the whole day` : undefined}
          left={showPercent
            ? <><span className="tnum">{`${data.value} of ${formatKpiValue(target)}`}</span> <span>{label}</span></>
            : `${pct}% of ${label}`} />
      ) : (
        <KpiFoot asOf={data.asOf} stale={data.stale} left={data.targetNote ?? 'no plan set'} />
      )}
    </div>
  )
}
