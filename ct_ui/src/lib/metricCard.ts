import type { KpiData, MetricValue } from '../types/card'

export function metricValueToKpi(mv: MetricValue): KpiData {
  return {
    value: mv.value === null ? '–' : String(mv.value),
    unit: mv.unit,
    delta: mv.delta ?? 0,
    deltaLabel: mv.delta_label,
    spark: mv.spark.map((x) => x ?? 0),
    good: 'up',
    foot: mv.display_name,
  }
}
