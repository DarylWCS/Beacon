import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { KpiCard } from './KpiCard'
import type { KpiData } from '../../types/card'

const base: KpiData = {
  variant: 'value', show: 'percent', value: '1,260', raw: 1260, unit: 'shippers', target: 1500,
  targetLabel: 'Plan', rag: 'amber', delta: 3, deltaLabel: 'vs yesterday', spark: [1, 2, 3], good: 'up',
  foot: 'Picks released', asOf: '2026-10-15T15:42:00',
}

const width = (id: string) => (screen.getByTestId(id) as HTMLElement).style.width

describe('KpiCard value variant', () => {
  it('shows the percent in its RAG colour, the bar, the tick and the fraction (acceptance 1)', () => {
    render(<KpiCard data={base} />)
    expect(screen.getByText('84')).toBeInTheDocument()
    expect(screen.getByText('%')).toBeInTheDocument()
    expect(screen.getByTestId('kpi-value').querySelector('[data-rag="amber"]')).not.toBeNull()
    expect(parseFloat(width('kpi-value-fill'))).toBeCloseTo((0.84 / 1.1) * 100, 1)
    expect(screen.getByTestId('kpi-value-tick').style.left).toContain(String((1 / 1.1) * 100).slice(0, 5))
    expect(screen.getByText('1,260 of 1,500')).toBeInTheDocument()
    expect(screen.getByText('plan')).toBeInTheDocument()
    expect(screen.getByText('15:42')).toBeInTheDocument()
    // no sparkline, no change badge
    expect(screen.queryByTestId('kpi-badge')).toBeNull()
    expect(document.querySelector('svg')).toBeNull()
  })

  it('shows the value large and the percent in the footer (acceptance 2)', () => {
    render(<KpiCard data={{ ...base, show: 'value' }} />)
    expect(screen.getByText('1,260')).toBeInTheDocument()
    expect(screen.getByText('84% of plan')).toBeInTheDocument()
  })

  it('clips over 110% and marks the number (acceptance 5)', () => {
    render(<KpiCard data={{ ...base, raw: 1770, value: '1,770', rag: 'green' }} />)
    expect(screen.getByText('118')).toBeInTheDocument()
    expect(screen.getByTestId('kpi-value-over')).toHaveTextContent('▸')
    expect(parseFloat(width('kpi-value-fill'))).toBe(100)
  })

  it('without a plan: text colour, no bar, "no plan set" (acceptance 6)', () => {
    render(<KpiCard data={{ ...base, target: null, rag: null }} />)
    expect(screen.queryByTestId('kpi-value-bar')).toBeNull()
    expect(screen.getByText('no plan set')).toBeInTheDocument()
    expect(screen.getByText('1,260')).toBeInTheDocument()
  })

  it('never divides by a zero plan', () => {
    render(<KpiCard data={{ ...base, target: 0 }} />)
    expect(screen.getByText('no plan set')).toBeInTheDocument()
  })

  it('says when the target is the plan so far', () => {
    render(<KpiCard data={{ ...base, target: 281.25, targetFull: 1500, raw: 300, value: '300', rag: 'green' }} />)
    expect(screen.getByText('plan so far')).toBeInTheDocument()
    expect(screen.getByText('107')).toBeInTheDocument()
  })

  it('leaves a card without a variant as the trend tile (acceptance 7)', () => {
    render(<KpiCard data={{ ...base, variant: undefined }} />)
    expect(screen.getByTestId('kpi-badge')).toBeInTheDocument()
    expect(screen.queryByTestId('kpi-value')).toBeNull()
  })
})
