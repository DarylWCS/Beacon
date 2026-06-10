import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithClient } from '../../test/queryWrapper'
import { AlertsBoard } from './AlertsBoard'
import { atlasApi } from '../../api/atlas'
import type { Alert } from '../../types/alert'

const A = (id: string, title: string, unread: boolean): Alert => ({
  id, sev: 'high', icon: 'alert', title, meta: 'Inventory · DC-South', time: '8m ago', unread,
  detail: {
    summary: 'summary-' + id, stats: [['On hand', '1,204']], series: [3, 2, 1],
    seriesLabel: 'trend', actions: ['Expedite', 'Dismiss'],
  },
})

beforeEach(() => vi.restoreAllMocks())

describe('AlertsBoard', () => {
  it('renders a card per alert with the alert/unread counts', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue([A('a1', 'Stockout risk', true), A('a2', 'Lane delay', false)])
    renderWithClient(<AlertsBoard />)
    expect(await screen.findByText('Stockout risk')).toBeInTheDocument()
    expect(screen.getByText('Lane delay')).toBeInTheDocument()
    expect(screen.getByText('2 alerts · 1 unread')).toBeInTheDocument()
  })
  it('opens an alert card into the detail drawer and marks it read', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue([A('a1', 'Stockout risk', true)])
    const markRead = vi.spyOn(atlasApi, 'markRead').mockResolvedValue({ status: 'ok' })
    renderWithClient(<AlertsBoard />)
    await userEvent.click(await screen.findByText('Stockout risk'))
    await waitFor(() => expect(markRead).toHaveBeenCalledWith('a1'))
    expect(screen.getByRole('heading', { name: /Stockout risk/ })).toBeInTheDocument()
  })
  it('marks all read from the toolbar', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue([A('a1', 'Stockout risk', true)])
    const markAll = vi.spyOn(atlasApi, 'markAllRead').mockResolvedValue({ status: 'ok' })
    renderWithClient(<AlertsBoard />)
    await screen.findByText('Stockout risk')
    await userEvent.click(screen.getByRole('button', { name: /Mark all read/ }))
    await waitFor(() => expect(markAll).toHaveBeenCalled())
  })
  it('shows an empty state when there are no alerts', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue([])
    renderWithClient(<AlertsBoard />)
    expect(await screen.findByText('No alerts')).toBeInTheDocument()
  })
})
