import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { KpiCard } from './KpiCard'
import type { KpiData } from '../../types/card'

const OTD: KpiData = {
  value: '94.2', unit: '%', delta: 1.8, deltaLabel: 'vs last wk',
  spark: [90, 91, 92, 94], good: 'up', foot: '12,840 shipments',
}

describe('KpiCard', () => {
  it('renders value, unit and delta label; the foot is only the tooltip', () => {
    render(<KpiCard data={OTD} />)
    expect(screen.getByText('94.2')).toBeInTheDocument()
    expect(screen.getByText('%')).toBeInTheDocument()
    expect(screen.queryByText('12,840 shipments')).toBeNull()
    expect(screen.getByTitle('12,840 shipments')).toBeInTheDocument()
    expect(screen.getByText('vs last wk')).toBeInTheDocument()
  })
  it('shows the change as plain coloured text with an arrow, not a pill', () => {
    const { container } = render(<KpiCard data={OTD} />)
    expect(container.querySelector('.pill')).toBeNull()
    expect(screen.getByTestId('kpi-badge')).toHaveTextContent('▲ 1.8pp')
    expect(screen.getByTestId('kpi-badge').style.color).toBe('var(--pos)')
  })
  it('a "down-is-good" metric going up is red', () => {
    const back: KpiData = { ...OTD, value: '312', unit: '', delta: 14, good: 'down', foot: '$1.2M value' }
    render(<KpiCard data={back} />)
    expect(screen.getByTestId('kpi-badge').style.color).toBe('var(--neg)')
    expect(screen.getByTestId('kpi-badge')).toHaveTextContent('▲ 14')
  })
  it('puts the time on the right of the one footer line, and says when it is stale', () => {
    const { rerender } = render(<KpiCard data={{ ...OTD, asOf: '2026-10-23T10:42:00' }} />)
    expect(screen.getByTestId('kpi-time')).toHaveTextContent('10:42')
    rerender(<KpiCard data={{ ...OTD, asOf: '2026-10-23T10:42:00', stale: true }} />)
    expect(screen.getByTestId('kpi-time')).toHaveTextContent('stale 10:42')
  })
})

describe('KpiCard with a target', () => {
  const withTarget: KpiData = { ...OTD, value: '1,200', unit: 'shippers', delta: 5, target: 1300, variance: -100,
    variancePct: -7.7, targetLabel: 'Budget picks', targetSpark: [1300, 1300, 1300, 1300] }

  it('shows the variance to target and says what it is against', () => {
    const { container } = render(<KpiCard data={withTarget} />)
    expect(screen.getByTestId('kpi-badge')).toHaveTextContent('▼ 7.7%')
    expect(screen.getByTestId('kpi-badge').style.color).toBe('var(--neg)')   // under budget, good is up
    expect(screen.getByText('vs budget picks')).toBeInTheDocument()
    expect(container.querySelector('[data-testid="spark-target"]')).toBeInTheDocument()
  })

  it('a percentage metric shows the variance in points', () => {
    render(<KpiCard data={{ ...OTD, target: 95, variance: -0.8, variancePct: -0.8, targetLabel: 'Target' }} />)
    expect(screen.getByTestId('kpi-badge')).toHaveTextContent('0.8pp')
  })

  it('without a target it is the change, as before', () => {
    render(<KpiCard data={OTD} />)
    expect(screen.getByTestId('kpi-badge')).toHaveTextContent('1.8pp')
    expect(screen.getByText('vs last wk')).toBeInTheDocument()
  })
})

describe('KpiCard fit', () => {
  it('keeps one headline size and lets the change wrap under a long value', () => {
    const long: KpiData = { ...OTD, value: '1,600.7', unit: 'units / hr', delta: 4.25 }
    const { container } = render(<KpiCard data={long} />)
    const value = container.querySelector('.tnum') as HTMLElement
    expect(value.style.fontSize).toBe('var(--fs-kpi)')
    expect((value.parentElement as HTMLElement).style.flexWrap).toBe('wrap')
    expect(screen.getByText(/4\.3/)).toBeInTheDocument()
  })
})
