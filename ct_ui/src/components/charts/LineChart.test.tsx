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

  it('marks the period in progress with a hollow point, on the actual only', () => {
    const series = [{ name: 'Picks', values: [1, 2], accent: true }, { name: 'Budget', values: [2, 2], role: 'target' as const }]
    const { queryAllByTestId, rerender } = render(<LineChart labels={['a', 'b (so far)']} series={series} partialLast />)
    expect(queryAllByTestId('line-partial')).toHaveLength(1)
    rerender(<LineChart labels={['a', 'b']} series={series} />)
    expect(queryAllByTestId('line-partial')).toHaveLength(0)
  })

  it('thins labels that would run into each other and always keeps the last', () => {
    const labels = Array.from({ length: 60 }, (_, i) => `D${i + 10}`)
    const { container } = render(<LineChart labels={labels} series={[{ name: 'A', values: labels.map(() => 1), accent: true }]} />)
    const shown = [...container.querySelectorAll('text')].map((t) => t.textContent!).filter((t) => t.startsWith('D'))
    expect(shown.length).toBeLessThan(20)
    expect(shown.at(-1)).toBe('D69')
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
    expect(stroke('target').getAttribute('stroke')).toBe('var(--plan)')
    expect(stroke('target').getAttribute('stroke-dasharray')).toBe('6 6')
    expect(stroke('previous').getAttribute('stroke')).toBe('var(--gray-300)')
    expect(container.querySelectorAll('g[data-role="target"] path')).toHaveLength(1)   // no fill
  })
})
