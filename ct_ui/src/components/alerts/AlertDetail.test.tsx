import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AlertDetail } from './AlertDetail'
import { alertQuestion } from './ask'
import type { Alert } from '../../types/alert'

const ALERT: Alert = {
  id: 'a1', sev: 'high', icon: 'alert', title: 'Stockout risk on SKU-1182',
  meta: 'Inventory · DC-South', time: '8m ago', unread: true,
  detail: {
    summary: 'Projected to stock out in 3 days at current outbound rate.',
    stats: [['On hand', '1,204'], ['Daily out', '410']],
    series: [10, 8, 6, 5, 3], seriesLabel: 'Projected on-hand (7d)',
    actions: ['Expedite PO #44120', 'Acknowledge', 'Dismiss'],
  },
}

describe('AlertDetail', () => {
  it('leads with the number and its trend', () => {
    const { container } = render(<AlertDetail alert={ALERT} onAsk={vi.fn()} />)
    expect(screen.getByRole('heading', { name: 'Stockout risk on SKU-1182' })).toBeInTheDocument()
    expect(screen.getByText('High')).toBeInTheDocument()
    expect(screen.getByText('1,204')).toHaveClass('alert-number')
    expect(container.querySelector('figure svg')).not.toBeNull()
    expect(screen.getByText('410')).toBeInTheDocument()
  })
  it('draws no trend for a check that has none, and makes no count the headline', () => {
    const { container } = render(<AlertDetail alert={{ ...ALERT, detail: { ...ALERT.detail, series: [0, 0] } }} onAsk={vi.fn()} />)
    expect(container.querySelector('figure')).toBeNull()
    expect(container.querySelector('.alert-number')).toBeNull()
    expect(screen.getByText('1,204')).toBeInTheDocument()
  })
  it('has a button per step, which asks Beacon to help with it', async () => {
    const onAsk = vi.fn()
    render(<AlertDetail alert={ALERT} onAsk={onAsk} />)
    // Acknowledge and Dismiss are not steps: reading the alert does them
    expect(screen.getAllByRole('button').map((b) => b.textContent)).toEqual(['Expedite PO #44120', 'Ask Beacon about this'])
    await userEvent.click(screen.getByRole('button', { name: 'Expedite PO #44120' }))
    expect(onAsk).toHaveBeenCalledWith(ALERT, 'Expedite PO #44120')
    expect(alertQuestion(ALERT, 'Expedite PO #44120')).toContain('Help me with this next step: “Expedite PO #44120”.')
  })
  it('offers no next step where there is none', () => {
    render(<AlertDetail alert={{ ...ALERT, detail: { ...ALERT.detail, actions: ['Dismiss'] } }} onAsk={vi.fn()} />)
    expect(screen.queryByText('Choose a next step')).toBeNull()
    expect(screen.getByRole('button', { name: 'Ask Beacon about this' })).toBeInTheDocument()
  })
  it('asks Beacon about the alert', async () => {
    const onAsk = vi.fn()
    render(<AlertDetail alert={ALERT} onAsk={onAsk} />)
    await userEvent.click(screen.getByRole('button', { name: 'Ask Beacon about this' }))
    expect(onAsk).toHaveBeenCalledWith(ALERT)
    expect(alertQuestion(ALERT)).toContain('Stockout risk on SKU-1182')
    expect(alertQuestion({ ...ALERT, detail: { ...ALERT.detail, summary: 'x'.repeat(4000) } }).length).toBeLessThan(700)
  })
})
