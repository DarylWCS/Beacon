import { describe, it, expect, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { LeftRail } from './LeftRail'
import type { Board, BoardGroup, Prefs } from '../../types/board'

const PREFS: Prefs = { theme: 'calm', accent: '#5B5BD6', density: 'comfortable', chat_side: 'right', rail_open: true, chat_open: false, dotgrid: false }

const BOARDS: Board[] = [
  { id: 'b1', name: 'Daily operations', icon: 'home', position: 0, cards: [{ id: 'c1' } as never, { id: 'c2' } as never] },
  { id: 'b2', name: 'Fulfillment', icon: 'truck', position: 1, cards: [] },
]

function props(over = {}) {
  return {
    boards: BOARDS, groups: [] as BoardGroup[], activeId: 'b1', open: true, alertsUnread: 0, prefs: PREFS,
    onPrefChange: vi.fn(), onShowBoards: vi.fn(), onToggleBoards: vi.fn(),
    onSelect: vi.fn(), onNewBoard: vi.fn(), onNewGroup: vi.fn(),
    onRenameBoard: vi.fn(), onDeleteBoard: vi.fn(), onMoveBoard: vi.fn(),
    onRenameGroup: vi.fn(), onDeleteGroup: vi.fn(),
    ...over,
  }
}

describe('LeftRail', () => {
  it('lists boards with their card counts and marks the active row', () => {
    render(<LeftRail {...props()} />)
    const daily = screen.getByText('Daily operations').closest('.rail-item')!
    expect(daily).toHaveTextContent('2')
    expect(daily).toHaveClass('active')
    expect(screen.getByText('Fulfillment').closest('.rail-item')).not.toHaveClass('active')
  })

  it('selects a board, creates a board, and creates a group', async () => {
    const p = props()
    render(<LeftRail {...p} />)
    await userEvent.click(screen.getByText('Fulfillment'))
    expect(p.onSelect).toHaveBeenCalledWith('b2')
    await userEvent.click(screen.getByRole('button', { name: /New board/ }))
    expect(p.onNewBoard).toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: /New group/ }))
    expect(p.onNewGroup).toHaveBeenCalled()
  })

  it('has the four items, with AI rules not available yet', () => {
    render(<LeftRail {...props({ open: false })} />)
    const names = within(screen.getByRole('navigation', { name: 'Main' })).getAllByRole('button').map((b) => b.textContent || b.getAttribute('aria-label'))
    expect(names).toEqual(['Boards', 'Board list', 'Chat', 'Alerts', 'AI rulesSoon', 'Settings'])
    expect(screen.getByRole('button', { name: /AI rules/ })).toBeDisabled()
  })

  it('hides only the list of boards when closed, and toggles it', async () => {
    const p = props({ open: false })
    render(<LeftRail {...p} />)
    expect(screen.queryByText('Fulfillment')).not.toBeInTheDocument()
    const toggle = screen.getByRole('button', { name: 'Board list' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(toggle)
    expect(p.onToggleBoards).toHaveBeenCalled()
  })

  it('goes back to the boards and opens the chat page', async () => {
    const p = props({ activeId: '__alerts__' })
    render(<LeftRail {...p} />)
    expect(screen.getByRole('button', { name: 'Boards' })).not.toHaveAttribute('aria-current')
    await userEvent.click(screen.getByRole('button', { name: 'Boards' }))
    expect(p.onShowBoards).toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Chat' }))
    expect(p.onSelect).toHaveBeenCalledWith('__chat__')
  })

  it('opens the settings from the foot of the menu', async () => {
    render(<LeftRail {...props()} />)
    expect(screen.queryByRole('button', { name: 'compact' })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Settings' }))
    expect(screen.getByRole('button', { name: 'compact' })).toBeInTheDocument()
  })

  it('renders Alerts with an unread badge and selects it', async () => {
    const p = props({ alertsUnread: 3 })
    render(<LeftRail {...p} />)
    const alertsBtn = screen.getByRole('button', { name: /Alerts/ })
    expect(alertsBtn).toHaveTextContent('3')
    await userEvent.click(alertsBtn)
    expect(p.onSelect).toHaveBeenCalledWith('__alerts__')
  })

  it('marks the Alerts entry active when it is the current board', () => {
    render(<LeftRail {...props({ activeId: '__alerts__' })} />)
    expect(screen.getByRole('button', { name: /Alerts/ })).toHaveClass('active')
  })

  it('renames a board inline from the ⋮ menu', async () => {
    const p = props()
    render(<LeftRail {...p} />)
    await userEvent.click(screen.getByRole('button', { name: 'Board options: Daily operations' }))
    await userEvent.click(screen.getByRole('button', { name: 'Rename' }))
    const input = screen.getByDisplayValue('Daily operations')
    await userEvent.clear(input)
    await userEvent.type(input, 'Renamed{Enter}')
    expect(p.onRenameBoard).toHaveBeenCalledWith('b1', 'Renamed')
  })

  it('deletes a board only after a confirm step', async () => {
    const p = props()
    render(<LeftRail {...p} />)
    await userEvent.click(screen.getByRole('button', { name: 'Board options: Fulfillment' }))
    await userEvent.click(screen.getByRole('button', { name: 'Delete' }))
    expect(p.onDeleteBoard).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: /Click to confirm/ }))
    expect(p.onDeleteBoard).toHaveBeenCalledWith('b2')
  })

  it('moves a board into a group from the ⋮ menu', async () => {
    const p = props({ groups: [{ id: 'g1', name: 'Ops', position: 0 }] })
    render(<LeftRail {...p} />)
    await userEvent.click(screen.getByRole('button', { name: 'Board options: Daily operations' }))
    const menu = screen.getByRole('menu')
    await userEvent.click(within(menu).getByRole('button', { name: 'Ops' }))
    expect(p.onMoveBoard).toHaveBeenCalledWith('b1', 'g1')
  })

  it('opens a group flyout and selects a board from it', async () => {
    const boards: Board[] = [{ id: 'b1', name: 'Daily operations', icon: 'home', position: 0, group_id: 'g1', cards: [] }]
    const p = props({ boards, groups: [{ id: 'g1', name: 'Ops', position: 0 }] })
    render(<LeftRail {...p} />)
    // grouped board is hidden until the group flyout is opened
    expect(screen.queryByText('Daily operations')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /^Ops/ }))   // open the flyout
    await userEvent.click(screen.getByText('Daily operations'))           // pick a board from it
    expect(p.onSelect).toHaveBeenCalledWith('b1')
  })
})

describe('LeftRail chart examples', () => {
  it('offers the examples board when the app can make one', async () => {
    const onExamplesBoard = vi.fn()
    render(<LeftRail {...props({ onExamplesBoard })} />)
    await userEvent.click(screen.getByRole('button', { name: /Chart examples/ }))
    expect(onExamplesBoard).toHaveBeenCalled()
  })
  it('without it there is no button', () => {
    render(<LeftRail {...props()} />)
    expect(screen.queryByRole('button', { name: /Chart examples/ })).toBeNull()
  })
})
