import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { LeftRail } from './LeftRail'
import type { Board } from '../../types/board'

const BOARDS: Board[] = [
  { id: 'b1', name: 'Daily operations', icon: 'home', position: 0, cards: [{ id: 'c1' } as never, { id: 'c2' } as never] },
  { id: 'b2', name: 'Fulfillment', icon: 'truck', position: 1, cards: [] },
]

function props(over = {}) {
  return { boards: BOARDS, activeId: 'b1', open: true, onSelect: vi.fn(), onNewBoard: vi.fn(), ...over }
}

describe('LeftRail', () => {
  it('lists boards with their card counts and marks the active one', () => {
    render(<LeftRail {...props()} />)
    expect(screen.getByRole('button', { name: /Daily operations/ })).toHaveClass('active')
    expect(screen.getByRole('button', { name: /Daily operations/ })).toHaveTextContent('2')
    expect(screen.getByRole('button', { name: /Fulfillment/ })).not.toHaveClass('active')
  })
  it('selects a board and creates a new one', async () => {
    const p = props()
    render(<LeftRail {...p} />)
    await userEvent.click(screen.getByRole('button', { name: /Fulfillment/ }))
    expect(p.onSelect).toHaveBeenCalledWith('b2')
    await userEvent.click(screen.getByRole('button', { name: /New board/ }))
    expect(p.onNewBoard).toHaveBeenCalled()
  })
  it('reflects collapsed state via data-open', () => {
    const { container } = render(<LeftRail {...props({ open: false })} />)
    expect(container.querySelector('.rail')).toHaveAttribute('data-open', 'false')
  })
})
