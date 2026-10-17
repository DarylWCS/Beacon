import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'
import { SparkBars } from './SparkBars'
import { TableCard } from '../cards/TableCard'
import { sparkBarRects } from '../../lib/chartMath'

describe('SparkBars', () => {
  it('draws one bar per point in the theme accent', () => {
    const { container } = render(<SparkBars values={[3, 5, 2, 8]} />)
    const bars = container.querySelectorAll('rect')
    expect(bars).toHaveLength(4)
    for (const b of bars) expect(b.getAttribute('fill')).toBe('var(--accent)')
  })

  it('stands bars on zero, so a negative point hangs below the zero line', () => {
    const { bars, zero } = sparkBarRects([4, -2], 20, 20)
    expect(bars[0].y + bars[0].h).toBeCloseTo(zero)          // positive: bottom on zero
    expect(bars[1].y).toBeCloseTo(zero)                      // negative: top on zero
    const { container } = render(<SparkBars values={[4, -2]} />)
    expect(container.querySelector('line')).toBeInTheDocument()
  })

  it('draws the period in progress lighter', () => {
    const { container } = render(<SparkBars values={[1, 2, 3]} lastPartial />)
    const op = [...container.querySelectorAll('rect')].map((r) => r.getAttribute('opacity'))
    expect(op).toEqual(['1', '1', '0.45'])
  })
})

describe('table spark columns', () => {
  const cols = [{ k: 'section', label: 'Section' }]
  it('a bar-style spark column draws bars; a plain one a line in the accent', () => {
    const bar = render(<TableCard data={{ cols: [...cols, { k: 't', label: 'T', type: 'spark', spark_style: 'bar' }],
      rows: [{ section: '01', t: [1, 2, 3] }] }} />)
    expect(bar.getByTestId('spark-bars')).toBeInTheDocument()
    bar.unmount()
    const line = render(<TableCard data={{ cols: [...cols, { k: 't', label: 'T', type: 'spark' }],
      rows: [{ section: '01', t: [1, 2, 3] }] }} />)
    const path = line.container.querySelector('[data-testid="table-spark"] path:last-of-type')!
    expect(path.getAttribute('stroke')).toBe('var(--accent)')
  })
})
