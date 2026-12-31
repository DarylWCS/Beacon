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
  it('shows the change with its sign in the status colour', () => {
    render(<KpiCard data={OTD} />)
    expect(screen.getByTestId('kpi-badge')).toHaveTextContent('+1.8pp')
    expect(screen.getByTestId('kpi-badge')).toHaveStyle({ color: 'var(--pos)' })
  })
  it('a "down-is-good" metric going up is red', () => {
    const back: KpiData = { ...OTD, value: '312', unit: '', delta: 14, good: 'down', foot: '$1.2M value' }
    render(<KpiCard data={back} />)
    expect(screen.getByTestId('kpi-badge')).toHaveStyle({ color: 'var(--neg)' })
    expect(screen.getByTestId('kpi-badge')).toHaveTextContent('+14')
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
    expect(screen.getByTestId('kpi-badge')).toHaveTextContent('−7.7%')
    expect(screen.getByTestId('kpi-badge')).toHaveStyle({ color: 'var(--neg)' })   // under budget, good is up
    expect(screen.getByText('vs budget picks')).toBeInTheDocument()
    expect(container.querySelector('[data-testid="spark-target"]')).toBeInTheDocument()
  })

  it('the gap takes the threshold status when there is one: amber is not red', () => {
    render(<KpiCard data={{ ...withTarget, rag: 'amber' }} />)
    expect(screen.getByTestId('kpi-badge')).toHaveStyle({ color: 'var(--warn)' })
    expect(screen.getByText('Amber')).toHaveClass('pill-warn')   // the tint is never the only sign
  })

  it('without a target the status is said in words, apart from the change', () => {
    render(<KpiCard data={{ ...OTD, rag: 'red' }} />)
    expect(screen.getByText('Red')).toHaveClass('pill-neg')
    expect(screen.getByTestId('kpi-badge')).toHaveStyle({ color: 'var(--pos)' })   // still improving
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
  it('shows a long value with its change', () => {
    const long: KpiData = { ...OTD, value: '1,600.7', unit: 'units / hr', delta: 4.25 }
    render(<KpiCard data={long} />)
    expect(screen.getByText('1,600.7')).toHaveClass('kpi-number')
    expect(screen.getByText(/4\.3/)).toBeInTheDocument()
  })
})
