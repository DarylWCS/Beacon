import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AddCardMenu } from './AddCardMenu'
import type { LibraryGroup } from '../../types/board'

const LIB: LibraryGroup[] = [
  { group: 'Summary stats', items: [
    { key: 'otd', label: 'On-time delivery', icon: 'truck', desc: 'KPI · delivery' },
    { key: 'fillrate', label: 'Order fill rate', icon: 'box', desc: 'KPI · fulfillment' },
  ] },
  { group: 'Charts', items: [{ key: 'revtrend', label: 'Revenue trend', icon: 'line', desc: 'Line · 12mo' }] },
]

describe('AddCardMenu', () => {
  it('renders grouped library items', () => {
    render(<AddCardMenu library={LIB} onAdd={vi.fn()} onClose={vi.fn()} />)
    expect(screen.getByText('Summary stats')).toBeInTheDocument()
    expect(screen.getByText('On-time delivery')).toBeInTheDocument()
    expect(screen.getByText('Revenue trend')).toBeInTheDocument()
  })
  it('filters by the search query (label or desc)', async () => {
    render(<AddCardMenu library={LIB} onAdd={vi.fn()} onClose={vi.fn()} />)
    await userEvent.type(screen.getByPlaceholderText('Search cards…'), 'fill')
    expect(screen.getByText('Order fill rate')).toBeInTheDocument()
    expect(screen.queryByText('Revenue trend')).not.toBeInTheDocument()
  })
  it('calls onAdd(key) then onClose when an item is clicked', async () => {
    const onAdd = vi.fn(), onClose = vi.fn()
    render(<AddCardMenu library={LIB} onAdd={onAdd} onClose={onClose} />)
    await userEvent.click(screen.getByText('On-time delivery'))
    expect(onAdd).toHaveBeenCalledWith('otd')
    expect(onClose).toHaveBeenCalled()
  })
  it('closes on outside click', () => {
    const onClose = vi.fn()
    render(<div><button data-testid="out">x</button><AddCardMenu library={LIB} onAdd={vi.fn()} onClose={onClose} /></div>)
    fireEvent.mouseDown(screen.getByTestId('out'))
    expect(onClose).toHaveBeenCalled()
  })
})
