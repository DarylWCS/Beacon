import { formatKpiValue, kpiDeltaSuffix } from './format'
import type { KpiData } from '../types/card'

/** The change beside a KPI: against its target when it has one, else since the last period. */
export function kpiChange(data: KpiData): {
  hasTarget: boolean
  up: boolean
  /** The change is in the direction that is good for this KPI. */
  isGood: boolean
  tone: 'pos' | 'neg' | 'warn'
  /** With its sign, unless nothing changed. A percentage's change is in points. */
  text: string
  isZero: boolean
} {
  const hasTarget = data.target != null && data.variance != null
  const amount = hasTarget ? data.variance! : data.delta
  const up = amount >= 0
  const isGood = (data.good === 'up' && up) || (data.good === 'down' && !up)
  // Against a target the change is the gap, and carries the threshold's status if it has one.
  const tone = hasTarget && data.rag
    ? ({ red: 'neg', amber: 'warn', green: 'pos' } as const)[data.rag]
    : isGood ? 'pos' : 'neg'
  const size = formatKpiValue(Math.abs(amount))
  const isZero = amount === 0
  const change = !hasTarget ? size + kpiDeltaSuffix(data.value, data.unit)
    : data.unit !== '%' && data.variancePct != null ? `${formatKpiValue(Math.abs(data.variancePct))}%`
      : size + (data.unit === '%' ? 'pp' : '')
  return { hasTarget, up, isGood, tone, isZero, text: `${isZero ? '' : up ? '+' : '−'}${change}` }
}

/** The big number as the KPI's card shows it: a value card can show its share of the target. */
export function kpiNumber(data: KpiData): { value: string; unit: string } {
  if (data.variant === 'value' && (data.show ?? 'percent') === 'percent' && data.target && data.raw != null) {
    return { value: String(Math.round((data.raw / data.target) * 100)), unit: '%' }
  }
  return { value: data.value, unit: data.unit }
}
