import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithClient } from '../../test/queryWrapper'
import { AlertsBell } from './AlertsBell'
import { atlasApi } from '../../api/atlas'
import type { Alert } from '../../types/alert'

const A = (id: string, title: string, unread: boolean): Alert => ({
  id, sev: 'high', icon: 'alert', title, meta: 'Inventory · DC-South', time: '8m ago', unread,
  detail: {
    summary: 'sum', stats: [['On hand', '1,204']], series: [3, 2, 1],
    seriesLabel: 'trend', actions: ['Expedite', 'Dismiss'],
  },
})

beforeEach(() => vi.restoreAllMocks())

describe('AlertsBell', () => {
  it('shows the unread count badge', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue([A('a1', 'Stockout risk', true), A('a2', 'Lane delay', true)])
    renderWithClient(<AlertsBell />)
    expect(await screen.findByText('2')).toBeInTheDocument()
  })
  it('opens the dropdown, opens an alert (marking it read), and shows the drawer', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue([A('a1', 'Stockout risk', true)])
    const markRead = vi.spyOn(atlasApi, 'markRead').mockResolvedValue({ status: 'ok' })
    renderWithClient(<AlertsBell />)
    await screen.findByText('1')
    await userEvent.click(screen.getByRole('button', { name: /Alerts/ }))
    await userEvent.click(screen.getByRole('button', { name: /Stockout risk/ }))
    await waitFor(() => expect(markRead).toHaveBeenCalledWith('a1'))
    expect(screen.getByRole('heading', { name: /Stockout risk/ })).toBeInTheDocument()
  })
  it('marks all read from the dropdown', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue([A('a1', 'Stockout risk', true)])
    const markAll = vi.spyOn(atlasApi, 'markAllRead').mockResolvedValue({ status: 'ok' })
    renderWithClient(<AlertsBell />)
    await screen.findByText('1')
    await userEvent.click(screen.getByRole('button', { name: /Alerts/ }))
    await userEvent.click(screen.getByRole('button', { name: /Mark all read/ }))
    await waitFor(() => expect(markAll).toHaveBeenCalled())
  })
  it('invokes onViewBoard from the dropdown footer', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue([A('a1', 'Stockout risk', true)])
    const onViewBoard = vi.fn()
    renderWithClient(<AlertsBell onViewBoard={onViewBoard} />)
    await screen.findByText('1')
    await userEvent.click(screen.getByRole('button', { name: 'Alerts' }))
    await userEvent.click(screen.getByRole('button', { name: /View Alerts Board/ }))
    expect(onViewBoard).toHaveBeenCalled()
  })
})
