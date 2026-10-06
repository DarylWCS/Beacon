import { describe, it, expect } from 'vitest'
import { metricValueToKpi, metricValueToLine, metricValueToBar, metricValueToDonut } from './metricCard'
import type { MetricValue } from '../types/card'

const mv: MetricValue = {
  metric: 'pick_count', display_name: 'Pick count', unit: '/hr',
  value: 142.5, delta: 8.3, delta_label: 'vs prev 24h',
  spark: [120, 131, 142],
}

describe('metricValueToKpi', () => {
  it('maps fields into KpiData', () => {
    const k = metricValueToKpi(mv)
    expect(k.value).toBe('142.5')
    expect(k.unit).toBe('/hr')
    expect(k.delta).toBe(8.3)
    expect(k.deltaLabel).toBe('vs prev 24h')
    expect(k.spark).toEqual([120, 131, 142])
    expect(k.good).toBe('up')
    expect(k.foot).toBe('Pick count')
  })

  it('renders null value as a dash', () => {
    const k = metricValueToKpi({ ...mv, value: null })
    expect(k.value).toBe('–')
  })

  it('uses the supplied direction', () => {
    const k = metricValueToKpi(mv, 'down')
    expect(k.good).toBe('down')
  })
  it('defaults direction to up', () => {
    expect(metricValueToKpi(mv).good).toBe('up')
  })
})

describe('dimensional mappers', () => {
  it('maps series → LineData', () => {
    const mv = { metric: 'm', display_name: 'Picks', unit: '', spark: [1, 2, 3], bucket_labels: ['a', 'b', 'c'] } as MetricValue
    const d = metricValueToLine(mv)
    expect(d.labels).toEqual(['a', 'b', 'c'])
    expect(d.series).toEqual([{ name: 'Picks', values: [1, 2, 3], accent: true }])
  })

  it('maps groups → BarData', () => {
    const mv = { metric: 'm', display_name: 'x', unit: '', groups: { labels: ['A', 'B'], values: [5, 3] } } as MetricValue
    expect(metricValueToBar(mv)).toEqual({ labels: ['A', 'B'], values: [5, 3] })
  })

  it('maps groups → DonutData segments', () => {
    const mv = { metric: 'm', display_name: 'x', unit: '', groups: { labels: ['A', 'B'], values: [5, 3] } } as MetricValue
    expect(metricValueToDonut(mv)).toEqual({ segments: [{ name: 'A', value: 5 }, { name: 'B', value: 3 }] })
  })

  it('mappers tolerate missing data', () => {
    const mv = { metric: 'm', display_name: 'x', unit: '' } as MetricValue
    expect(metricValueToLine(mv).labels).toEqual([])
    expect(metricValueToLine(mv).series[0].values).toEqual([])
    expect(metricValueToBar(mv).values).toEqual([])
    expect(metricValueToDonut(mv).segments).toEqual([])
  })
})

describe('metric definitions fields', () => {
  it('passes the threshold colour to the KPI', () => {
    expect(metricValueToKpi({ ...mv, rag: 'amber' }).rag).toBe('amber')
    expect(metricValueToKpi(mv).rag).toBeNull()
  })

  it('labels the bucket in progress', () => {
    const line = metricValueToLine({ ...mv, bucket_labels: ['10:00', '11:00'], partial_last_bucket: true })
    expect(line.labels).toEqual(['10:00', '11:00 (so far)'])
    expect(metricValueToLine({ ...mv, bucket_labels: ['10:00'] }).labels).toEqual(['10:00'])
  })
})
