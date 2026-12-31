import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithClient } from '../../test/queryWrapper'
import { AlertFeed } from './AlertFeed'
import { atlasApi } from '../../api/atlas'
import type { Alert } from '../../types/alert'

const alert = (i: number): Alert => ({
  id: `a${i}`, sev: 'high', icon: 'alert', title: `Alert ${i}`, meta: 'Receiving', time: '8m ago', unread: i === 0,
  detail: { summary: 'sum', stats: [], series: [3, 2, 1], seriesLabel: 'trend', actions: ['Dismiss'] },
})

beforeEach(() => vi.restoreAllMocks())

describe('AlertFeed', () => {
  it('shows the first six and links to the rest', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue(Array.from({ length: 8 }, (_, i) => alert(i)))
    const onViewAll = vi.fn()
    renderWithClient(<AlertFeed onAsk={vi.fn()} onViewAll={onViewAll} />)
    expect(await screen.findByText('Alert 5')).toBeInTheDocument()
    expect(screen.queryByText('Alert 6')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'View all 8 alerts' }))
    expect(onViewAll).toHaveBeenCalled()
  })
  it('opens an alert, marking it read', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue([alert(0)])
    const markRead = vi.spyOn(atlasApi, 'markRead').mockResolvedValue({ status: 'ok' })
    renderWithClient(<AlertFeed onAsk={vi.fn()} onViewAll={vi.fn()} />)
    await userEvent.click(await screen.findByRole('button', { name: /Alert 0/ }))
    await waitFor(() => expect(markRead).toHaveBeenCalledWith('a0'))
    expect(screen.getByRole('dialog', { name: 'Alert detail' })).toBeInTheDocument()
  })
  it('says so when there are none, and does not claim that when it cannot tell', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue([])
    const { unmount } = renderWithClient(<AlertFeed onAsk={vi.fn()} onViewAll={vi.fn()} />)
    expect(await screen.findByText('No alerts.')).toBeInTheDocument()
    unmount()
    vi.spyOn(atlasApi, 'listAlerts').mockRejectedValue(new Error('down'))
    renderWithClient(<AlertFeed onAsk={vi.fn()} onViewAll={vi.fn()} />)
    expect(await screen.findByText('Alerts are unavailable.')).toBeInTheDocument()
    expect(screen.queryByText('No alerts.')).toBeNull()
  })
})
