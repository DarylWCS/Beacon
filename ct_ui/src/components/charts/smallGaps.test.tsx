import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { BarChart } from './BarChart'
import { BarCard } from '../cards/BarCard'
import { KpiCard } from '../cards/KpiCard'
import { metricValueToKpi } from '../../lib/metricCard'

describe('vertical bars: target line and RAG colours', () => {
  it('draws the target across every bar and colours bars by their RAG', () => {
    const { container, getByTestId } = render(
      <BarChart labels={['a', 'b', 'c']} values={[5, 8, 2]} target={6} rag={['amber', null, 'red']} />)
    expect(getByTestId('bar-target')).toBeInTheDocument()
    const fills = [...container.querySelectorAll('[data-testid="bar-fill"]')].map((r) => r.getAttribute('fill'))
    expect(fills).toEqual(['var(--warn-bar)', 'var(--data)', 'var(--neg-bar)'])
  })

  it('keeps each bar\'s colour with it when sorted', () => {
    const { container } = render(<BarCard data={{ labels: ['a', 'b'], values: [1, 9], sort: 'desc', rag: ['red', 'green'], target: 4 }} />)
    const bars = [...container.querySelectorAll('[data-testid="bar-fill"]')].map((r) => r.getAttribute('fill'))
    expect(bars).toEqual(['var(--data-strong)', 'var(--neg-bar)'])          // b (green) first, then a (red)
    expect(container.querySelector('[data-testid="bar-target"]')).toBeInTheDocument()
  })

  it('without a target or RAG it is drawn as before', () => {
    const { container } = render(<BarChart labels={['a']} values={[3]} />)
    expect(container.querySelector('[data-testid="bar-target"]')).toBeNull()
    expect(container.querySelector('[data-testid="bar-fill"]')!.getAttribute('fill')).toBe('var(--data)')
  })
})

describe('KPI says why there is no target', () => {
  it('shows the note when the target could not be read', () => {
    const k = metricValueToKpi({ metric: 'p', display_name: 'Picks', unit: '', value: 5, delta: 2,
      target: null, target_note: 'No Budget picks for this period.' })
    render(<KpiCard data={k} />)
    expect(screen.getByTitle(/No Budget picks for this period\./)).toBeInTheDocument()
  })

  it('shows a partial-coverage note beside a real target', () => {
    const k = metricValueToKpi({ metric: 'p', display_name: 'Picks', unit: '', value: 5, target: 4, variance: 1,
      variance_pct: 25, target_label: 'Budget picks', target_note: 'Budget picks covers 4 of 7 buckets in the window.' })
    render(<KpiCard data={k} />)
    expect(screen.getByText('vs budget picks')).toBeInTheDocument()
    expect(screen.getByText('vs budget picks')).toHaveAttribute('title', expect.stringContaining('covers 4 of 7'))
  })

  it('no note without a target asked for', () => {
    render(<KpiCard data={metricValueToKpi({ metric: 'p', display_name: 'P', unit: '', value: 1 })} />)
    expect(screen.getByTestId('kpi-foot').querySelector('[title*="Budget"]')).toBeNull()
  })
})
