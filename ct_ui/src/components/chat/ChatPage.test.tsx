import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithClient } from '../../test/queryWrapper'
import { assistantApi } from '../../api/assistant'
import { ChatPage } from './ChatPage'
import type { Board } from '../../types/board'

const BOARD: Board = { id: 'b1', name: 'Operations', icon: 'home', position: 0, cards: [], variables: [{ key: 'date', value: null }, { key: 'facility', value: '1' }, { key: 'section', value: null }] }
const BOARDS = [BOARD, { ...BOARD, id: 'b2', name: 'Receiving' }]
const now = new Date().toISOString()
const CHATS = [
  { id: 's1', title: 'Why is scratch up?', board_id: 'b1', last_activity_at: now },
  { id: 's2', title: null, board_id: 'gone', last_activity_at: now },
  { id: 's3', title: 'Which receipts are late?', board_id: 'b2', last_activity_at: '2024-03-05T09:00:00Z' },
]
const props = (over = {}) => ({
  board: BOARD, boards: BOARDS, messages: [], busy: false, sessionId: null as string | null,
  onSend: vi.fn(), onStop: vi.fn(), onNew: vi.fn(), onOpen: vi.fn(), ...over,
})

beforeEach(() => {
  vi.restoreAllMocks()
  vi.spyOn(assistantApi, 'getSuggestions').mockResolvedValue({ suggestions: [] })
})

describe('ChatPage', () => {
  it('lists today’s chats apart from earlier ones and opens the one picked', async () => {
    vi.spyOn(assistantApi, 'listSessions').mockResolvedValue(CHATS)
    const p = props({ sessionId: 's1' })
    renderWithClient(<ChatPage {...p} />)
    const today = await screen.findByRole('region', { name: 'Today' })
    expect(within(today).getAllByRole('button')).toHaveLength(2)
    expect(within(today).getByRole('button', { name: /Untitled chat/ })).toBeInTheDocument()
    expect(within(today).getByRole('button', { name: /Why is scratch/ })).toHaveAttribute('aria-current', 'true')
    const old = within(screen.getByRole('region', { name: 'Earlier' })).getByRole('button')
    expect(old).toHaveTextContent('5 Mar 2024 · Receiving')
    await userEvent.click(old)
    expect(p.onOpen).toHaveBeenCalledWith(CHATS[2])
  })
  it('names the open chat, its board and the variables that are set', async () => {
    vi.spyOn(assistantApi, 'listSessions').mockResolvedValue(CHATS)
    renderWithClient(<ChatPage {...props({ sessionId: 's1' })} />)
    expect(await screen.findByRole('heading', { level: 1, name: 'Why is scratch up?' })).toBeInTheDocument()
    const head = within(screen.getByRole('banner'))
    expect(head.getByText('Operations').parentElement).toHaveTextContent('Board Operations')
    expect(head.getByText('Today').parentElement).toHaveTextContent('Date Today')
    expect(head.getByText('1').parentElement).toHaveTextContent('Facility 1')
    expect(head.queryByText(/^Section/)).toBeNull()
  })
  it('starts a new chat with the cursor in the box', async () => {
    vi.spyOn(assistantApi, 'listSessions').mockResolvedValue([])
    const p = props()
    renderWithClient(<ChatPage {...p} />)
    expect(await screen.findByText('No chats yet.')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'New chat' }))
    expect(p.onNew).toHaveBeenCalled()
    expect(screen.getByRole('textbox', { name: 'Message' })).toHaveFocus()
  })
  it('does not say there are no chats when it cannot tell', async () => {
    vi.spyOn(assistantApi, 'listSessions').mockRejectedValue(new Error('down'))
    renderWithClient(<ChatPage {...props()} />)
    expect(await screen.findByText('Your chats are unavailable.')).toBeInTheDocument()
    expect(screen.queryByText('No chats yet.')).toBeNull()
  })
})
