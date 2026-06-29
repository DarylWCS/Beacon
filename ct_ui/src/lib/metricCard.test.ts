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

import { metricValueToLine as mLine, metricValueToBar as mBar, metricValueToDonut as mDonut } from './metricCard'

describe('dimensional mappers', () => {
  it('maps series → LineData', () => {
    const mv = { metric: 'm', display_name: 'Picks', unit: '', spark: [1, 2, 3], bucket_labels: ['a', 'b', 'c'] } as MetricValue
    const d = mLine(mv)
    expect(d.labels).toEqual(['a', 'b', 'c'])
    expect(d.series).toEqual([{ name: 'Picks', values: [1, 2, 3], accent: true }])
  })

  it('maps groups → BarData', () => {
    const mv = { metric: 'm', display_name: 'x', unit: '', groups: { labels: ['A', 'B'], values: [5, 3] } } as MetricValue
    expect(mBar(mv)).toEqual({ labels: ['A', 'B'], values: [5, 3] })
  })

  it('maps groups → DonutData segments', () => {
    const mv = { metric: 'm', display_name: 'x', unit: '', groups: { labels: ['A', 'B'], values: [5, 3] } } as MetricValue
    expect(mDonut(mv)).toEqual({ segments: [{ name: 'A', value: 5 }, { name: 'B', value: 3 }] })
  })

  it('mappers tolerate missing data', () => {
    const mv = { metric: 'm', display_name: 'x', unit: '' } as MetricValue
    expect(mLine(mv).labels).toEqual([])
    expect(mBar(mv).values).toEqual([])
    expect(mDonut(mv).segments).toEqual([])
  })
})
