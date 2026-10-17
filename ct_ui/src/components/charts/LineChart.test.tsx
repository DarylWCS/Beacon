import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'
import { LineChart } from './LineChart'

const SERIES = [
  { name: 'Actual', values: [10, 20, 15, 30], accent: true },
  { name: 'Plan', values: [12, 18, 20, 22], dashed: true },
]

describe('LineChart', () => {
  it('renders a path per series and a legend entry per series', () => {
    const { container, getAllByText } = render(
      <LineChart labels={['Q1', 'Q2', 'Q3', 'Q4']} series={SERIES} />
    )
    expect(container.querySelectorAll('path').length).toBeGreaterThanOrEqual(2)
    expect(getAllByText('Actual').length).toBeGreaterThanOrEqual(1)
    expect(getAllByText('Plan').length).toBeGreaterThanOrEqual(1)
  })
  it('renders y-axis gridline labels via the yfmt formatter', () => {
    const { container } = render(
      <LineChart labels={['Q1', 'Q2']} series={[{ name: 'A', values: [0, 100], accent: true }]} yfmt={(v) => `$${v}`} />
    )
    const texts = Array.from(container.querySelectorAll('text')).map((t) => t.textContent)
    expect(texts.some((t) => t?.startsWith('$'))).toBe(true)
  })

  it('draws a target dashed grey and last year light grey, without area fill', () => {
    const { container } = render(
      <LineChart labels={['a', 'b']} series={[
        { name: 'Picks', values: [1, 2], accent: true },
        { name: 'Budget', values: [2, 2], role: 'target' },
        { name: 'Last year', values: [1, 1], role: 'previous' },
      ]} />,
    )
    const stroke = (role: string) => container.querySelector(`g[data-role="${role}"] path`)!
    expect(stroke('target').getAttribute('stroke')).toBe('var(--gray-400)')
    expect(stroke('target').getAttribute('stroke-dasharray')).toBe('4 4')
    expect(stroke('previous').getAttribute('stroke')).toBe('var(--gray-300)')
    expect(container.querySelectorAll('g[data-role="target"] path')).toHaveLength(1)   // no fill
  })
})
