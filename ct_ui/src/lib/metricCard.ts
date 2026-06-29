import type { KpiData, LineData, BarData, DonutData, MetricValue } from '../types/card'

export function metricValueToKpi(mv: MetricValue, good: 'up' | 'down' = 'up'): KpiData {
  return {
    value: mv.value === null || mv.value === undefined ? '–' : String(mv.value),
    unit: mv.unit,
    delta: mv.delta ?? 0,
    deltaLabel: mv.delta_label ?? '',
    spark: (mv.spark ?? []).map((x) => x ?? 0),
    good,
    foot: mv.display_name,
  }
}

export function metricValueToLine(mv: MetricValue): LineData {
  return {
    labels: mv.bucket_labels ?? [],
    series: [{ name: mv.display_name, values: mv.spark ?? [], accent: true }],
  }
}

export function metricValueToBar(mv: MetricValue): BarData {
  return { labels: mv.groups?.labels ?? [], values: mv.groups?.values ?? [] }
}

export function metricValueToDonut(mv: MetricValue): DonutData {
  const labels = mv.groups?.labels ?? []
  const values = mv.groups?.values ?? []
  return { segments: labels.map((name, i) => ({ name, value: values[i] ?? 0 })) }
}
