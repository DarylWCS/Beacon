import { describe, it, expect } from 'vitest'
import { metricValueToKpi } from './metricCard'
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
