import { formatKpiValue } from '../../lib/format'
import { KpiFoot } from './KpiFoot'
import type { KpiData } from '../../types/card'

/** The bar reads to 110% of the target; past that it clips and the number gets ▸, the
 *  same rule as the bullet graph's. */
export const OVER = 1.1

const RAG_COLOUR = { red: 'var(--neg)', amber: 'var(--warn)', green: 'var(--pos)' } as const

/**
 * The KPI value card: how far through the plan the warehouse is now. One number or
 * percentage in its RAG colour, a 6px bar to value ÷ target (a tick at 100%), and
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
  const colour = hasTarget && data.rag ? RAG_COLOUR[data.rag] : 'var(--text)'
  const fill = hasTarget && data.rag ? RAG_COLOUR[data.rag] : 'var(--data)'
  const showPercent = (data.show ?? 'percent') === 'percent' && hasTarget
  const cut = data.targetFull != null && data.targetFull !== target
  const label = (data.targetLabel ?? 'target').toLowerCase() + (cut ? ' so far' : '')

  return (
    <div data-testid="kpi-value" style={{ display: 'flex', flexDirection: 'column', height: '100%',
      justifyContent: 'space-between', gap: 10, minWidth: 0 }}>
      <div className="tnum" data-rag={hasTarget ? data.rag ?? undefined : undefined}
        style={{ fontSize: 'var(--fs-kpi)', fontWeight: 700, letterSpacing: '-0.02em', lineHeight: 1, color: colour,
          minWidth: 0, maxWidth: '100%', overflowWrap: 'anywhere' }}>
        {showPercent ? pct : data.value}
        <span style={{ fontSize: 'var(--fs-lg)', fontWeight: 600, color: 'var(--text-soft)', marginLeft: 3 }}>
          {showPercent ? '%' : data.unit}
        </span>
        {over && <span data-testid="kpi-value-over" style={{ fontSize: 'var(--fs-lg)', marginLeft: 3 }}>▸</span>}
      </div>
      {hasTarget && (
        <div data-testid="kpi-value-bar" style={{ position: 'relative', height: 12, display: 'flex', alignItems: 'center' }}>
          <div style={{ position: 'absolute', left: 0, right: 0, height: 6, borderRadius: 3, background: 'var(--gray-100)' }} />
          <div data-testid="kpi-value-fill" style={{ position: 'absolute', left: 0, height: 6, borderRadius: 3,
            background: fill, width: `${(Math.min(Math.max(ratio ?? 0, 0), OVER) / OVER) * 100}%` }} />
          <div data-testid="kpi-value-tick" style={{ position: 'absolute', left: `calc(${(1 / OVER) * 100}% - 1px)`,
            width: 2, height: 12, background: 'var(--gray-900)', borderRadius: 1 }} />
        </div>
      )}
      {hasTarget ? (
        <KpiFoot asOf={data.asOf} stale={data.stale}
          title={cut ? `The plan so far; ${formatKpiValue(data.targetFull!)} for the whole day` : undefined}
          left={showPercent
            ? <><span className="mono">{`${data.value} of ${formatKpiValue(target)}`}</span> <span>{label}</span></>
            : `${pct}% of ${label}`} />
      ) : (
        <KpiFoot asOf={data.asOf} stale={data.stale} left={data.targetNote ?? 'no plan set'} />
      )}
    </div>
  )
}
