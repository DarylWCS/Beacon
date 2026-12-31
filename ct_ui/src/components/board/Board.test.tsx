import { describe, it, expect, vi, beforeEach } from 'vitest'
import { act, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Board } from './Board'
import { renderWithClient as render } from '../../test/queryWrapper'
import type { Card } from '../../types/card'
import { useToastStore } from '../../store/toast'
import type { Board as BoardT } from '../../types/board'

const BOARD: BoardT = {
  id: 'b1', name: 'Daily operations', icon: 'home', position: 0,
  cards: [
    { id: 'k1', key: 'otd', type: 'kpi', title: 'On-time delivery', span: 1, position: 0,
      data: { value: '94.2', unit: '%', delta: 1, deltaLabel: 'x', spark: [1, 2], good: 'up', foot: 'f' } },
  ],
}
const LIB = [{ group: 'Summary stats', items: [{ key: 'fillrate', label: 'Order fill rate', icon: 'box', desc: 'KPI' }] }]

function actions() {
  return { onAddCard: vi.fn(), onRemoveCard: vi.fn(), onDuplicateCard: vi.fn(), onRefreshCard: vi.fn(), onReorder: vi.fn(), onUnbindCard: vi.fn() }
}
beforeEach(() => useToastStore.setState({ toasts: [] }))

// The real dialog loads reports through react-query; here it is enough to see it open.
vi.mock('./ConnectReportDialogContainer', () => ({
  ConnectReportDialogContainer: ({ card }: { card: Card }) => <div role="dialog">Connect to report: {card.title}</div>,
}))

describe('Board', () => {
  it('renders the toolbar title, card count, and the cards', () => {
    render(<Board board={BOARD} library={LIB} {...actions()} />)
    expect(screen.getByRole('heading', { name: 'Daily operations' })).toBeInTheDocument()
    expect(screen.getByText(/1 card/)).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'On-time delivery' })).toBeInTheDocument()
  })
  it('counts the cards that are red or amber, and says nothing when none is', () => {
    const kpi = (id: string, rag?: 'red' | 'amber' | 'green') => ({ ...BOARD.cards[0], id, title: id, data: { ...BOARD.cards[0].data, rag } }) as Card
    const { rerender } = render(<Board board={{ ...BOARD, cards: [kpi('a', 'red'), kpi('b', 'amber'), kpi('c', 'green')] }} library={LIB} {...actions()} />)
    expect(screen.getByText('Boards · 3 cards · 2 off target')).toBeInTheDocument()
    rerender(<Board board={{ ...BOARD, cards: [kpi('c', 'green'), kpi('d')] }} library={LIB} {...actions()} />)
    expect(screen.getByText('Boards · 2 cards')).toBeInTheDocument()
  })
  it('asks about the board', async () => {
    const onAsk = vi.fn()
    render(<Board board={BOARD} library={LIB} {...actions()} onAsk={onAsk} />)
    await userEvent.click(screen.getByRole('button', { name: 'Ask about this board' }))
    expect(onAsk).toHaveBeenCalledOnce()
  })
  it('opens AddCardMenu and adds a card', async () => {
    const a = actions()
    render(<Board board={BOARD} library={LIB} {...a} />)
    await userEvent.click(screen.getByRole('button', { name: /Add card/ }))
    await userEvent.click(screen.getByText('Order fill rate'))
    expect(a.onAddCard).toHaveBeenCalledWith('fillrate')
  })
  it('opens the report picker on a newly added Report card', async () => {
    const a = actions()
    const lib = [{ group: 'Query results', items: [{ key: 'blank_report', label: 'Report', icon: 'table', desc: 'Table' }] }]
    render(<Board board={BOARD} library={lib} {...a} />)
    await userEvent.click(screen.getByRole('button', { name: /Add card/ }))
    await userEvent.click(screen.getByText('Report'))
    expect(a.onAddCard).toHaveBeenCalledWith('blank_report', expect.any(Function))
    expect(screen.queryByText(/Connect to report:/)).not.toBeInTheDocument()   // not before it exists

    const created = { id: 'r1', key: 'blank_report', type: 'table', title: 'New report', span: 4, position: 1,
      data: { cols: [], rows: [] } } as Card
    act(() => a.onAddCard.mock.calls[0][1](created))
    expect(screen.getByText('Connect to report: New report')).toBeInTheDocument()
  })
  it('fires onRemoveCard from a card menu', async () => {
    const a = actions()
    render(<Board board={BOARD} library={LIB} {...a} />)
    await userEvent.click(screen.getByRole('button', { name: 'Card options' }))
    await userEvent.click(screen.getByRole('button', { name: /Remove/ }))
    expect(a.onRemoveCard).toHaveBeenCalledWith('k1')
  })
  it('shows the empty state for a board with no cards', () => {
    render(<Board board={{ ...BOARD, cards: [] }} library={LIB} {...actions()} />)
    expect(screen.getByText('This board is empty')).toBeInTheDocument()
  })
})
