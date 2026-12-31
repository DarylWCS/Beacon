import { describe, it, expect } from 'vitest'
import { render, fireEvent, screen } from '@testing-library/react'
import { Heatmap } from './Heatmap'
import { StackedBar } from './StackedBar'
import { heatLevel, segmentColor } from '../../lib/chartMath'
import type { HeatmapData } from '../../types/card'

const DATA: HeatmapData = {
  rows: ['06:00', '07:00'], cols: ['Mon 12', 'Tue 13'], unit: 'picks',
  values: [[4, null], [10, 2]], target: 10,
}

describe('Heatmap', () => {
  it('draws a cell per pair, hatches the gaps and borders cells at the target', () => {
    const { container } = render(<Heatmap data={DATA} />)
    expect(container.querySelectorAll('[data-cell]')).toHaveLength(4)
    const gap = container.querySelector('[data-cell="0:1"]')!
    expect(gap.getAttribute('data-null')).toBe('true')
    expect(gap.getAttribute('fill')).toMatch(/^url\(#/)
    expect(container.querySelector('[data-cell="1:0"]')!.getAttribute('stroke')).toBe('var(--gray-900)')
    expect(container.querySelector('[data-cell="0:0"]')!.getAttribute('stroke')).toBe('none')
  })

  it('has a legend from the lowest to the highest value', () => {
    render(<Heatmap data={DATA} />)
    const legend = screen.getByTestId('heatmap-legend')
    expect(legend.textContent).toMatch(/^2.*10/)
  })

  it('tells "no data" apart on hover', () => {
    const { container } = render(<Heatmap data={DATA} />)
    fireEvent.mouseEnter(container.querySelector('[data-cell="0:1"]')!)
    expect(screen.getByRole('tooltip')).toHaveTextContent('Tue 13 · 06:00no data')
  })

  it('labels every few columns past 14', () => {
    const cols = Array.from({ length: 28 }, (_, i) => `D${i}`)
    const { container } = render(<Heatmap data={{ ...DATA, cols, values: [cols.map(() => 1), cols.map(() => 2)] }} />)
    const labels = [...container.querySelectorAll('text')].filter((t) => /^D\d+$/.test(t.textContent ?? ''))
    expect(labels.length).toBeLessThan(15)
  })

  it('ramps faint to full, the other way when lower is better', () => {
    expect(heatLevel(0, 0, 10)).toBeCloseTo(0.08)
    expect(heatLevel(10, 0, 10)).toBeCloseTo(1)
    expect(heatLevel(10, 0, 10, true)).toBeCloseTo(0.08)
  })
})

describe('StackedBar', () => {
  const stacked = {
    labels: ['Mon', 'Tue'], unit: 'picks',
    series: [{ name: '01', values: [5, 6] }, { name: '02', values: [3, 1] }, { name: 'Other', values: [2, 2], other: true }],
  }

  it('stacks the segments with Other in grey and totals in the tooltip', () => {
    const { container } = render(<StackedBar data={stacked} />)
    expect(container.querySelectorAll('[data-seg]')).toHaveLength(6)
    expect(container.querySelector('[data-seg="Other"]')!.getAttribute('fill')).toBe('var(--seg-other)')
    fireEvent.mouseEnter(container.querySelector('[data-stack="Mon"]')!)
    expect(screen.getByRole('tooltip')).toHaveTextContent(/Total\s*10 picks/)
  })

  it('draws across when asked', () => {
    const { container } = render(<StackedBar data={{ ...stacked, horizontal: true }} />)
    const seg = container.querySelector('[data-seg="01"]')!
    expect(Number(seg.getAttribute('width'))).toBeGreaterThan(Number(seg.getAttribute('height')))
  })

  it('starts near-black, then shades of the user\'s colour, with Other grey', () => {
    expect(segmentColor({}, 0)).toBe('var(--data-strong)')
    expect(segmentColor({}, 1)).toBe('color-mix(in srgb, var(--accent) 75%, #fff)')
    expect(segmentColor({ other: true }, 3)).toBe('var(--seg-other)')
  })
})
