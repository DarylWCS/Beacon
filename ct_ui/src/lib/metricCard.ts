import type { KpiData, MetricValue } from '../types/card'

export function metricValueToKpi(mv: MetricValue, good: 'up' | 'down' = 'up'): KpiData {
  return {
    value: mv.value === null ? '–' : String(mv.value),
    unit: mv.unit,
    delta: mv.delta ?? 0,
    deltaLabel: mv.delta_label,
    spark: mv.spark.map((x) => x ?? 0),
    good,
    foot: mv.display_name,
  }
}
