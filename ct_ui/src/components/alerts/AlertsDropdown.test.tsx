import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AlertsDropdown } from './AlertsDropdown'
import type { Alert } from '../../types/alert'

const A = (id: string, title: string, unread: boolean): Alert => ({
  id, sev: 'high', icon: 'alert', title, meta: 'Inventory · DC-South', time: '8m ago', unread,
  detail: { summary: '', stats: [], series: [1, 2], seriesLabel: '', actions: [] },
})
const ALERTS = [A('a1', 'Stockout risk', true), A('a2', 'Fill-rate dip', false)]

function props(over = {}) {
  return {
    alerts: ALERTS, unread: 1,
    onOpenAlert: vi.fn(), onMarkAllRead: vi.fn(), onClose: vi.fn(),
    ...over,
  }
}

describe('AlertsDropdown', () => {
  it('renders the header with the new-count chip and all rows', () => {
    render(<AlertsDropdown {...props()} />)
    expect(screen.getByText('Alerts')).toBeInTheDocument()
    expect(screen.getByText('1 new')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Stockout risk/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Fill-rate dip/ })).toBeInTheDocument()
  })
  it('opens an alert when its row is clicked', async () => {
    const p = props()
    render(<AlertsDropdown {...p} />)
    await userEvent.click(screen.getByRole('button', { name: /Stockout risk/ }))
    expect(p.onOpenAlert).toHaveBeenCalledWith('a1')
  })
  it('fires mark-all-read', async () => {
    const p = props()
    render(<AlertsDropdown {...p} />)
    await userEvent.click(screen.getByRole('button', { name: /Mark all read/ }))
    expect(p.onMarkAllRead).toHaveBeenCalled()
  })
  it('hides the new-count chip when there are no unread', () => {
    render(<AlertsDropdown {...props({ unread: 0 })} />)
    expect(screen.queryByText(/new/)).not.toBeInTheDocument()
  })
  it('selects the alerts board from the footer and closes', async () => {
    const onViewBoard = vi.fn()
    const p = props({ onViewBoard })
    render(<AlertsDropdown {...p} />)
    await userEvent.click(screen.getByRole('button', { name: /View Alerts Board/ }))
    expect(onViewBoard).toHaveBeenCalled()
    expect(p.onClose).toHaveBeenCalled()
  })
})
