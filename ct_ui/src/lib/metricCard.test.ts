import { describe, it, expect } from 'vitest'
import { metricValueToKpi, metricValueToLine, metricValueToBar, metricValueToDonut, bucketLabels } from './metricCard'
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

describe('metricValueToLine with one series per group', () => {
  it('draws one coloured line per group', () => {
    const line = metricValueToLine({ metric: 'm', display_name: 'M', unit: '', bucket_labels: ['a', 'b'],
      series: [{ name: '01', values: [1, 2] }, { name: '02', values: [3, 4] }] })
    expect(line.series.map((s) => s.name)).toEqual(['01', '02'])
    expect(line.series[0].color).toBeTruthy()
    expect(line.series[0].color).not.toBe(line.series[1].color)
  })
})

describe('bucketLabels', () => {
  it('shows the day of the month for daily buckets, with the month where it changes', () => {
    const { axis, tip } = bucketLabels(['2026-09-29T00:00:00', '2026-09-30T00:00:00', '2026-10-01T00:00:00', '2026-10-02T00:00:00'], '1d')
    expect(axis).toEqual(['29 Sep', '30', '1 Oct', '2'])
    expect(tip[2]).toBe('Thu 1 Oct')
  })
  it('shows the time for hourly buckets, with the date at midnight', () => {
    const { axis, tip } = bucketLabels(['2026-10-08T22:00:00', '2026-10-08T23:00:00', '2026-10-09T00:00:00', '2026-10-09T01:00:00'], '1h')
    expect(axis).toEqual(['22:00', '23:00', '9 Oct', '01:00'])
    expect(tip[0]).toBe('Thu 8 Oct 22:00')
  })
  it('shows the month for monthly buckets and leaves padding blank', () => {
    expect(bucketLabels(['', '2026-12-01T00:00:00', '2027-01-01T00:00:00'], '1M').axis).toEqual(['', 'Dec 26', 'Jan 27'])
  })
  it('marks the bucket in progress on the axis and in the tooltip', () => {
    const line = metricValueToLine({ metric: 'm', display_name: 'M', unit: '', partial_last_bucket: true,
      bucket_labels: ['2026-10-08T00:00:00', '2026-10-09T00:00:00'], spark: [1, 2] }, '1d')
    expect(line.labels).toEqual(['8 Oct', '9 (so far)'])
    expect(line.tipLabels).toEqual(['Thu 8 Oct', 'Fri 9 Oct (so far)'])
  })
})

describe('metricValueToKpi value', () => {
  it('shows at most one decimal place, thousands separated', () => {
    const kpi = metricValueToKpi({ metric: 'm', display_name: 'M', unit: '', value: 1600.7376207447592 })
    expect(kpi.value).toBe((1600.7).toLocaleString(undefined, { maximumFractionDigits: 1 }))
    expect(metricValueToKpi({ metric: 'm', display_name: 'M', unit: '', value: 42 }).value).toBe('42')
  })
})
