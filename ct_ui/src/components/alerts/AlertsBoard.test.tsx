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

/** Narrow enough that the detail opens in a drawer. */
const narrow = (matches: boolean) => vi.stubGlobal('matchMedia', () => ({ matches, addEventListener: vi.fn(), removeEventListener: vi.fn() }))

beforeEach(() => { vi.restoreAllMocks(); narrow(false) })

describe('AlertsBoard', () => {
  it('lists every alert, the first one open, with the alert/unread counts', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue([A('a1', 'Stockout risk', true), A('a2', 'Lane delay', false)])
    renderWithClient(<AlertsBoard onAsk={vi.fn()} />)
    const markRead = vi.spyOn(atlasApi, 'markRead')
    expect(await screen.findByRole('button', { name: /Stockout risk/ })).toHaveAttribute('aria-current', 'true')
    expect(screen.getByRole('heading', { name: 'Stockout risk' })).toBeInTheDocument()
    expect(markRead).not.toHaveBeenCalled()   // shown, but nobody has read it yet
    expect(screen.getByText('Lane delay')).toBeInTheDocument()
    expect(screen.getByText('Alerts · 2 alerts · 1 unread')).toBeInTheDocument()
  })
  it('opens the alert that is picked and marks it read', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue([A('a1', 'Stockout risk', true)])
    const markRead = vi.spyOn(atlasApi, 'markRead').mockResolvedValue({ status: 'ok' })
    renderWithClient(<AlertsBoard onAsk={vi.fn()} />)
    await userEvent.click(await screen.findByRole('button', { name: /Stockout risk/ }))
    await waitFor(() => expect(markRead).toHaveBeenCalledWith('a1'))
    expect(screen.getByRole('heading', { name: /Stockout risk/ })).toBeInTheDocument()
  })
  it('opens on the alert another page linked to', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue([A('a1', 'Stockout risk', false), A('a2', 'Lane delay', false)])
    renderWithClient(<AlertsBoard onAsk={vi.fn()} initialId="a2" />)
    expect(await screen.findByRole('heading', { name: 'Lane delay' })).toBeInTheDocument()
  })
  it('marks all read from the toolbar', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue([A('a1', 'Stockout risk', true)])
    const markAll = vi.spyOn(atlasApi, 'markAllRead').mockResolvedValue({ status: 'ok' })
    renderWithClient(<AlertsBoard onAsk={vi.fn()} />)
    await screen.findByRole('button', { name: /Stockout risk/ })
    await userEvent.click(screen.getByRole('button', { name: /Mark all read/ }))
    await waitFor(() => expect(markAll).toHaveBeenCalled())
  })
  it('shows an empty state when there are no alerts', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue([])
    renderWithClient(<AlertsBoard onAsk={vi.fn()} />)
    expect(await screen.findByRole('heading', { name: 'No alerts need a decision.' })).toBeInTheDocument()
    expect(screen.queryByRole('group', { name: 'Show' })).toBeNull()
  })
  it('filters by severity, and shows the detail of one that is still listed', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue([A('a1', 'Stockout risk', true), { ...A('a2', 'Lane delay', false), sev: 'med' }])
    renderWithClient(<AlertsBoard onAsk={vi.fn()} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Medium' }))
    expect(screen.getByRole('button', { name: 'Medium' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.queryByText('Stockout risk')).toBeNull()
    expect(screen.getByRole('heading', { name: 'Lane delay' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Low' }))
    expect(screen.getByText('No low alerts.')).toBeInTheDocument()
    expect(screen.queryByRole('complementary')).toBeNull()
  })
  it('opens the detail in a drawer where there is no room beside the list', async () => {
    narrow(true)
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue([A('a1', 'Stockout risk', false)])
    renderWithClient(<AlertsBoard onAsk={vi.fn()} />)
    const row = await screen.findByRole('button', { name: /Stockout risk/ })
    expect(screen.queryByRole('dialog')).toBeNull()
    await userEvent.click(row)
    expect(screen.getByRole('dialog', { name: 'Alert detail' })).toBeInTheDocument()
  })
  it('counts the unread high and medium alerts in the heading, whatever is filtered', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue([
      A('a1', 'One', true), { ...A('a2', 'Two', true), sev: 'med' }, { ...A('a3', 'Three', true), sev: 'low' }, A('a4', 'Four', false),
    ])
    renderWithClient(<AlertsBoard onAsk={vi.fn()} />)
    expect(await screen.findByRole('heading', { name: 'Two alerts need a decision.' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Low' }))
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Two alerts need a decision.')
    expect(screen.getAllByRole('listitem')).toHaveLength(1)
  })
  it('says one alert in the singular', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue([A('a1', 'Stockout risk', true)])
    renderWithClient(<AlertsBoard onAsk={vi.fn()} />)
    expect(await screen.findByRole('heading', { name: 'One alert needs a decision.' })).toBeInTheDocument()
  })
  it('does not say there are no alerts when it cannot tell', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockRejectedValue(new Error('down'))
    renderWithClient(<AlertsBoard onAsk={vi.fn()} />)
    expect(await screen.findByText('Alerts are unavailable.')).toBeInTheDocument()
    expect(screen.queryByText(/No alerts/)).toBeNull()
  })
})
