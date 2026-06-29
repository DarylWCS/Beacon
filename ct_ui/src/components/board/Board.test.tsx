import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Board } from './Board'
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

describe('Board', () => {
  it('renders the toolbar title, card count, and the cards', () => {
    render(<Board board={BOARD} library={LIB} {...actions()} />)
    expect(screen.getByRole('heading', { name: 'Daily operations' })).toBeInTheDocument()
    expect(screen.getByText(/1 card/)).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'On-time delivery' })).toBeInTheDocument()
  })
  it('opens AddCardMenu and adds a card', async () => {
    const a = actions()
    render(<Board board={BOARD} library={LIB} {...a} />)
    await userEvent.click(screen.getByRole('button', { name: /Add card/ }))
    await userEvent.click(screen.getByText('Order fill rate'))
    expect(a.onAddCard).toHaveBeenCalledWith('fillrate')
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
