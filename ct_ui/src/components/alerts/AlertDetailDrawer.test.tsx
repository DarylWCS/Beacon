import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AlertDetailDrawer } from './AlertDetailDrawer'
import type { Alert } from '../../types/alert'

const ALERT: Alert = {
  id: 'a1', sev: 'high', icon: 'alert', title: 'Stockout risk on SKU-1182',
  meta: 'Inventory · DC-South', time: '8m ago', unread: true,
  detail: {
    summary: 'Projected to stock out in 3 days at current outbound rate.',
    stats: [['On hand', '1,204'], ['Daily out', '410'], ['Days left', '2.9'], ['Open POs', '1']],
    series: [10, 8, 6, 5, 3], seriesLabel: 'Projected on-hand (7d)',
    actions: ['Expedite PO #44120', 'Acknowledge', 'Dismiss'],
  },
}

describe('AlertDetailDrawer', () => {
  it('renders nothing when alert is null', () => {
    const { container } = render(<AlertDetailDrawer alert={null} onClose={vi.fn()} onAction={vi.fn()} />)
    expect(container.querySelector('.drawer')).toBeNull()
  })
  it('renders the title block, severity pill, summary, stats and actions', () => {
    render(<AlertDetailDrawer alert={ALERT} onClose={vi.fn()} onAction={vi.fn()} />)
    expect(screen.getByRole('heading', { name: /Stockout risk on SKU-1182/ })).toBeInTheDocument()
    expect(screen.getByText(/High severity/)).toBeInTheDocument()
    expect(screen.getByText(/Projected to stock out/)).toBeInTheDocument()
    expect(screen.getByText('On hand')).toBeInTheDocument()
    expect(screen.getByText('1,204')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Expedite PO #44120/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Acknowledge/ })).toBeInTheDocument()
  })
  it('fires onAction(label, true) for the primary and (label, false) for secondary', async () => {
    const onAction = vi.fn()
    render(<AlertDetailDrawer alert={ALERT} onClose={vi.fn()} onAction={onAction} />)
    await userEvent.click(screen.getByRole('button', { name: /Expedite PO #44120/ }))
    expect(onAction).toHaveBeenCalledWith('Expedite PO #44120', true)
    await userEvent.click(screen.getByRole('button', { name: /Dismiss/ }))
    expect(onAction).toHaveBeenCalledWith('Dismiss', false)
  })
})
