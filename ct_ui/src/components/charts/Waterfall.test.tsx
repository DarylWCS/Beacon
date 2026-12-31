import { describe, it, expect } from 'vitest'
import { render, fireEvent, screen } from '@testing-library/react'
import { Waterfall } from './Waterfall'
import { waterfallBars } from '../../lib/chartMath'
import { metricValueToLine } from '../../lib/metricCard'
import type { WaterfallData } from '../../types/card'

const DATA: WaterfallData = {
  unit: 'h', steps: [
    { name: 'Release', value: 3.5, kind: 'delta' }, { name: 'Pick', value: 6, kind: 'delta' },
    { name: 'Pack', value: 1.5, kind: 'delta' }, { name: 'Rework saved', value: -1, kind: 'delta' },
    { name: 'Load', value: 2, kind: 'delta' }, { name: 'Order to dispatch', value: 12, kind: 'total' },
  ],
}

describe('Waterfall', () => {
  it('six rows draw five deltas and one total, joined by connectors', () => {
    const { container } = render(<Waterfall data={DATA} />)
    const kinds = [...container.querySelectorAll('[data-kind]')].map((g) => g.getAttribute('data-kind'))
    expect(kinds).toEqual(['delta', 'delta', 'delta', 'delta', 'delta', 'total'])
    expect(container.querySelectorAll('[data-testid="waterfall-connector"]')).toHaveLength(5)
    const fills = [...container.querySelectorAll('[data-testid="waterfall-bar"]')].map((r) => r.getAttribute('fill'))
    expect(fills[0]).toBe('color-mix(in srgb, var(--accent) 48%, #fff)')   // up
    expect(fills[3]).toBe('color-mix(in srgb, var(--accent) 20%, #fff)')   // down
    expect(fills[5]).toBe('var(--data-strong)')          // total
  })

  it('floats each delta from the running total; a total stands on zero', () => {
    const bars = waterfallBars(DATA.steps)
    expect(bars.map((b) => [b.from, b.to])).toEqual([[0, 3.5], [3.5, 9.5], [9.5, 11], [11, 10], [10, 12], [0, 12]])
  })

  it('shows the step and the running total on hover', () => {
    const { container } = render(<Waterfall data={DATA} />)
    fireEvent.mouseEnter(container.querySelector('[data-step="Pick"]')!)
    expect(screen.getByRole('tooltip')).toHaveTextContent('+6 h · running 9.5')
  })
})

describe('last year on a line', () => {
  it('adds a light grey "Last year" series', () => {
    const l = metricValueToLine({ metric: 'p', display_name: 'Picks', unit: '', spark: [1, 2],
      bucket_labels: ['2026-10-01', '2026-10-02'], series_ly: [3, 4] }, '1d')
    expect(l.series.map((s) => [s.name, s.role])).toEqual([['Picks', undefined], ['Last year', 'previous']])
  })
})
