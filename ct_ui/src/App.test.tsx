import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import App from './App'
import { renderWithClient } from './test/queryWrapper'

const board = (id: string, name: string) => ({ id, name, icon: 'grid', position: 0, group_id: null, variables: [], cards: [] })
const alert = (id: string, title: string) => ({
  id, sev: 'high', icon: 'alert', title, meta: 'Inventory', time: '8m ago', unread: true,
  detail: { summary: 'sum', stats: [], series: [], seriesLabel: '', actions: [] },
})
const DATA: Record<string, unknown> = {
  '/boards': [board('b1', 'Daily'), board('b2', 'Returns')],
  '/alerts': [alert('a1', 'Stockout risk'), alert('a2', 'Lane delay')],
  '/prefs': { theme: 'calm', accent: '', density: 'comfortable', chat_side: 'right', rail_open: true, chat_open: false, dotgrid: false },
}
const fetchMock = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async (url) =>
  new Response(JSON.stringify(DATA[url.replace('/api/v1', '').split('?')[0]] ?? []), { status: 200 }))

beforeEach(() => {
  localStorage.clear()
  fetchMock.mockClear()
  vi.stubGlobal('fetch', fetchMock)
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }))
})
const openAt = (path: string) => { window.history.replaceState(null, '', path); renderWithClient(<App />) }
const menu = (name: string | RegExp) => screen.findByRole('button', { name })

describe('App', () => {
  it('opens on the Briefing, and names a board in the address only while one is open', async () => {
    openAt('/')
    expect(await screen.findByRole('heading', { name: /Two decisions are waiting/ })).toBeInTheDocument()
    expect(window.location.search).toBe('')
    await userEvent.click(await menu('Boards'))
    await waitFor(() => expect(window.location.search).toBe('?board=b1'))
    await userEvent.click(await menu('Briefing'))
    await waitFor(() => expect(window.location.search).toBe(''))
  })
  it('opens the board a link names, and remembers it', async () => {
    openAt('/?board=b2')
    expect(await screen.findByRole('heading', { level: 1, name: 'Returns' })).toBeInTheDocument()
    expect(localStorage.getItem('beacon.board')).toBe('b2')
  })
  it('asks about a board in a new chat, with the cursor in the message box', async () => {
    openAt('/?board=b2')
    await userEvent.click(await menu('Ask about this board'))
    expect(await screen.findByRole('heading', { level: 1, name: 'New chat' })).toBeInTheDocument()
    expect(document.activeElement).toBe(document.getElementById('chat-composer'))
  })
  it('opens an alert from the Briefing on the Alerts page and marks it read; the menu opens the first', async () => {
    openAt('/')
    await userEvent.click(await menu('Lane delay'))
    expect(screen.getByRole('heading', { level: 2, name: 'Lane delay' })).toBeInTheDocument()
    expect(fetchMock.mock.calls.some(([url, init]) => /alerts\/a2/.test(url) && init?.method !== 'GET')).toBe(true)
    await userEvent.click(await menu('Briefing'))
    await userEvent.click(await menu(/^Alerts/))
    expect(screen.getByRole('heading', { level: 2, name: 'Stockout risk' })).toBeInTheDocument()
  })
})
