import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { LineChart } from './LineChart'
import { Sparkline } from './Sparkline'
import { KpiCard } from '../cards/KpiCard'
import { gappedPath } from '../../lib/chartMath'
import { metricValueToKpi, metricValueToLine } from '../../lib/metricCard'

describe('0 is a target, null is none', () => {
  it('breaks a path at nulls instead of dropping to zero', () => {
    const d = gappedPath([1, null, 3, 4], (i) => i * 10, (v) => v)
    expect(d).toBe('M0.0 1.0 M20.0 3.0 L30.0 4.0')
    expect(gappedPath([0, 0], (i) => i, (v) => v)).toBe('M0.0 0.0 L1.0 0.0')   // zeros are drawn
  })

  it('a line keeps the target gaps from the API', () => {
    const l = metricValueToLine({ metric: 'p', display_name: 'P', unit: '', spark: [1, 2, 3],
      bucket_labels: ['2026-10-01', '2026-10-02', '2026-10-03'], target_series: [null, 2, 2] }, '1d')
    expect(l.series[1].values).toEqual([null, 2, 2])
    const { container } = render(<LineChart labels={l.labels} series={l.series} />)
    expect(container.querySelector('g[data-role="target"] path')!.getAttribute('d')).toMatch(/^M[\d.]+ [\d.]+ L/)
  })

  it('the KPI sparkline overlay skips the gaps', () => {
    const { container } = render(<Sparkline values={[1, 2, 3]} overlay={[null, 2, 2]} />)
    expect(container.querySelector('[data-testid="spark-target"]')!.getAttribute('d')!.startsWith('M')).toBe(true)
    const none = render(<Sparkline values={[1, 2, 3]} overlay={[null, null, null]} />)
    expect(none.container.querySelector('[data-testid="spark-target"]')).toBeNull()
  })

  it('a zero target is a target: the badge is the plain difference, red when lower is good', () => {
    const k = metricValueToKpi({ metric: 'shorts', display_name: 'Shorts', unit: 'lines', value: 5,
      target: 0, variance: 5, variance_pct: null, target_label: 'Target' }, 'down')
    expect(k.target).toBe(0)
    const { container } = render(<KpiCard data={k} />)
    expect(screen.getByTestId('kpi-badge')).toHaveTextContent('5')
    expect(container.querySelector('.pill-neg')).toBeInTheDocument()
    expect(screen.getByText('vs target')).toBeInTheDocument()
  })

  it('no target (null) leaves the KPI as it was', () => {
    const k = metricValueToKpi({ metric: 'p', display_name: 'P', unit: '', value: 5, delta: 2, target: null,
      target_note: 'No Budget picks for this period.' })
    expect(k.target).toBeUndefined()
  })
})
