import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithClient } from '../../test/queryWrapper'
import { BriefingPage } from './BriefingPage'
import { atlasApi } from '../../api/atlas'
import * as metrics from '../../api/metrics'
import type { Alert } from '../../types/alert'
import type { Board } from '../../types/board'
import type { Card, KpiData, MetricValue } from '../../types/card'

const A = (id: string, title: string, sev: Alert['sev'] = 'high', unread = true): Alert => ({
  id, sev, icon: 'alert', title, meta: 'Inventory · DC-South', time: '8m ago', unread,
  detail: { summary: 'summary-' + id, stats: [], series: [], seriesLabel: '', actions: ['Expedite', 'Notify planner', 'Dismiss'] },
})
const kpi = (id: string, title: string, over: Partial<KpiData> = {}): Card => ({
  id, key: id, type: 'kpi', title, span: 1, position: 0,
  data: { value: '94.2', unit: '%', delta: 1.8, deltaLabel: 'vs last wk', spark: [1, 2, 3], good: 'up', foot: '', ...over },
})
const board = (cards: Card[] = []): Board => ({ id: 'b1', name: 'Daily', icon: 'grid', position: 0, group_id: null, cards })

function show(alerts: Alert[] | Error, cards: Card[] = []) {
  const spy = vi.spyOn(atlasApi, 'listAlerts')
  if (alerts instanceof Error) spy.mockRejectedValue(alerts)
  else spy.mockResolvedValue(alerts)
  const p = { onAskAbout: vi.fn(), onAsk: vi.fn(), onOpenAlert: vi.fn(), onViewAlerts: vi.fn() }
  renderWithClient(<BriefingPage board={board(cards)} {...p} />)
  return p
}

beforeEach(() => {
  vi.restoreAllMocks()
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }))
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date(2026, 11, 31, 9, 0))
})
afterEach(() => vi.useRealTimers())

describe('BriefingPage', () => {
  it('greets by the clock and counts the high and medium alerts, read or not', async () => {
    show([A('a1', 'Stockout risk'), A('a2', 'Lane delay', 'med', false), A('a3', 'Digest ready', 'low')])
    expect(await screen.findByRole('heading', { name: 'Good morning. Two decisions are waiting.' })).toBeInTheDocument()
    expect(screen.getByText('Thursday 31 December · morning briefing')).toBeInTheDocument()
    expect(screen.getAllByRole('listitem')).toHaveLength(2)
    expect(screen.queryByText('Digest ready')).toBeNull()
    expect(screen.queryByRole('button', { name: 'See all alerts' })).toBeNull()
  })

  it('has its own words for one, for none, and for the afternoon', async () => {
    vi.setSystemTime(new Date(2026, 11, 31, 14, 0))
    show([A('a1', 'Stockout risk')])
    expect(await screen.findByRole('heading', { name: 'Good afternoon. One decision is waiting.' })).toBeInTheDocument()
    show([])
    expect(await screen.findByRole('heading', { name: 'Good afternoon. Nothing needs a decision.' })).toBeInTheDocument()
  })

  it('lists five and links to the rest', async () => {
    const p = show(Array.from({ length: 7 }, (_, i) => A(`a${i}`, `Alert ${i}`)))
    expect(await screen.findByRole('heading', { name: /Seven decisions/ })).toBeInTheDocument()
    expect(screen.getAllByRole('listitem')).toHaveLength(5)
    await userEvent.click(screen.getByRole('button', { name: 'See all alerts' }))
    expect(p.onViewAlerts).toHaveBeenCalledOnce()
  })

  it('opens an alert from its statement, and asks Beacon about a step', async () => {
    const alert = A('a1', 'Stockout risk')
    const p = show([alert])
    await userEvent.click(await screen.findByRole('button', { name: 'Stockout risk' }))
    expect(p.onOpenAlert).toHaveBeenCalledWith(alert)
    expect(screen.queryByRole('button', { name: 'Dismiss' })).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Notify planner' }))
    expect(p.onAskAbout).toHaveBeenCalledWith(alert, 'Notify planner')
  })

  it('sends a follow-up, but not an empty one', async () => {
    const p = show([])
    await userEvent.click(screen.getByRole('button', { name: 'Ask Beacon' }))
    expect(p.onAsk).not.toHaveBeenCalled()
    await userEvent.type(screen.getByRole('textbox', { name: 'Ask a follow-up' }), 'Which lanes are late?{Enter}')
    expect(p.onAsk).toHaveBeenCalledWith('Which lanes are late?')
  })

  it('does not say nothing is waiting when it cannot tell', async () => {
    show(new Error('down'))
    expect(await screen.findByText('Alerts are unavailable. Try again in a moment.')).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(/^Good morning\.$/)
  })
})

describe('the key figures', () => {
  it('splits the KPI cards by status, and draws the trend of the ones to watch', () => {
    show([], [kpi('k1', 'On-time delivery'), kpi('k2', 'Backorders', { value: '312', unit: '', delta: -14, rag: 'red' })])
    const onTrack = screen.getByRole('region', { name: 'On track' })
    expect(within(onTrack).getByRole('listitem')).toHaveTextContent('On-time delivery+1.8pp94.2%')
    expect(onTrack.querySelector('svg')).toBeNull()
    const watch = screen.getByRole('region', { name: 'Watch' })
    expect(within(watch).getByRole('listitem')).toHaveTextContent('Backorders−14312')
    expect(watch.querySelector('svg')).not.toBeNull()
  })
  it('shows at most four on track', () => {
    show([], Array.from({ length: 6 }, (_, i) => kpi(`k${i}`, `KPI ${i}`)))
    expect(within(screen.getByRole('region', { name: 'On track' })).getAllByRole('listitem')).toHaveLength(4)
  })
  it('has no panel for a board without KPI cards', () => {
    show([], [{ ...kpi('k1', 'A line'), type: 'line' }])
    expect(screen.queryByRole('complementary')).toBeNull()
  })
  it('reads a metric card as the board does, and never calls an unread one on track', async () => {
    vi.spyOn(metrics, 'getMetricValue').mockImplementation(async (b) => {
      if (b.metric_id === 'broken') throw new Error('down')
      return { metric: b.metric_id, display_name: 'Picks', unit: '%', value: b.metric_id === 'empty' ? null : 88, delta: 0, spark: [1, 2], rag: 'amber' } as MetricValue
    })
    const live = (id: string) => ({ ...kpi(id, `Card ${id}`), data: {}, metric_binding: { metric_id: id, window: '7d', bucket: '1d' } })
    show([], [live('picks'), live('broken'), live('empty')])
    expect(await screen.findByText('One figure is unavailable.')).toBeInTheDocument()
    expect(within(screen.getByRole('region', { name: 'Watch' })).getAllByRole('listitem')).toHaveLength(1)
    expect(screen.getByText('88%')).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'On track' })).toBeNull()
  })
})
