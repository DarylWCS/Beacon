import { describe, it, expect, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { BoardsBar } from './BoardsBar'
import type { Board, BoardGroup } from '../../types/board'

const board = (n: number, group_id: string | null = null): Board => ({ id: `b${n}`, name: `Board ${n}`, icon: 'grid', position: n, group_id, cards: [] })
const many = (n: number) => Array.from({ length: n }, (_, i) => board(i + 1))
const GROUPS: BoardGroup[] = [{ id: 'g1', name: 'Ops', position: 0 }]

function props(over = {}) {
  return {
    boards: many(3), groups: [] as BoardGroup[], activeId: 'b1',
    onSelect: vi.fn(), onNewBoard: vi.fn(), onNewGroup: vi.fn(), onExamplesBoard: vi.fn(), onQuestionsBoard: vi.fn(),
    onRenameBoard: vi.fn(), onDeleteBoard: vi.fn(), onMoveBoard: vi.fn(), onRenameGroup: vi.fn(), onDeleteGroup: vi.fn(),
    ...over,
  }
}
const click = (name: string | RegExp) => userEvent.click(screen.getByRole('button', { name }))
const chips = () => screen.getAllByRole('button', { name: /^Board \d+$/ }).map((b) => b.textContent)

describe('BoardsBar', () => {
  it('has a chip per board, the open one pressed, and selects another', async () => {
    const p = props()
    render(<BoardsBar {...p} />)
    expect(chips()).toEqual(['Board 1', 'Board 2', 'Board 3'])
    expect(screen.getAllByRole('button', { pressed: true }).map((b) => b.textContent)).toEqual(['Board 1'])
    expect(screen.queryByRole('button', { name: 'More' })).toBeNull()
    await click('Board 2')
    expect(p.onSelect).toHaveBeenCalledWith('b2')
    await click('New board')
    expect(p.onNewBoard).toHaveBeenCalledOnce()
  })

  it('shows six boards in full, and with seven the first five and More', async () => {
    const p = props({ boards: many(6) })
    const { rerender } = render(<BoardsBar {...p} />)
    expect(chips()).toHaveLength(6)
    rerender(<BoardsBar {...p} boards={many(7)} />)
    expect(chips()).toEqual(['Board 1', 'Board 2', 'Board 3', 'Board 4', 'Board 5'])
    await click('More')
    await userEvent.click(within(screen.getByRole('menu')).getByRole('button', { name: 'Board 7' }))
    expect(p.onSelect).toHaveBeenCalledWith('b7')
    expect(screen.queryByRole('menu')).toBeNull()
  })

  it('gives the open board a chip even when it is not among the first', () => {
    render(<BoardsBar {...props({ boards: many(8), activeId: 'b8' })} />)
    expect(chips()).toEqual(['Board 1', 'Board 2', 'Board 3', 'Board 4', 'Board 8'])
  })

  it('renames the open board; Escape leaves it alone', async () => {
    const p = props()
    render(<BoardsBar {...p} />)
    await click('Board options: Board 1')
    await click('Rename')
    await userEvent.keyboard('x{Escape}')
    expect(p.onRenameBoard).not.toHaveBeenCalled()
    await click('Board options: Board 1')
    await click('Rename')
    const input = screen.getByRole('textbox', { name: 'Board name' })
    await userEvent.clear(input)
    await userEvent.type(input, 'Renamed{Enter}')
    expect(p.onRenameBoard).toHaveBeenCalledWith('b1', 'Renamed')
  })

  it('deletes the open board only after a confirm step', async () => {
    const p = props()
    render(<BoardsBar {...p} />)
    await click('Board options: Board 1')
    await click('Delete')
    expect(p.onDeleteBoard).not.toHaveBeenCalled()
    await click('Click to confirm')
    expect(p.onDeleteBoard).toHaveBeenCalledWith('b1')
  })

  it('moves the open board into a group and out of one', async () => {
    const p = props({ groups: GROUPS })
    const { rerender } = render(<BoardsBar {...p} />)
    await click('Board options: Board 1')
    await click('Ops')
    expect(p.onMoveBoard).toHaveBeenLastCalledWith('b1', 'g1')
    rerender(<BoardsBar {...p} boards={[board(1, 'g1'), board(2)]} />)
    await click('Board options: Board 1')
    expect(screen.getByRole('button', { name: 'Ops' })).toBeDisabled()
    await click('Remove from group')
    expect(p.onMoveBoard).toHaveBeenLastCalledWith('b1', null)
  })

  it('offers a new group and the example boards from the board menu', async () => {
    const p = props()
    render(<BoardsBar {...p} />)
    for (const name of ['New group', 'Chart examples', 'Question examples']) {
      await click('Board options: Board 1')
      await click(name)
    }
    for (const fn of [p.onNewGroup, p.onExamplesBoard, p.onQuestionsBoard]) expect(fn).toHaveBeenCalledOnce()
  })

  it('lists each group with its boards under More, and renames and deletes the group', async () => {
    const p = props({ boards: [board(1), board(2, 'g1')], groups: [...GROUPS, { id: 'g2', name: 'Empty', position: 1 }] })
    render(<BoardsBar {...p} />)
    await click('More')
    expect(within(screen.getByRole('group', { name: 'Ops' })).getByRole('button', { name: 'Board 2' })).toBeInTheDocument()
    expect(screen.getByRole('group', { name: 'Empty' })).toHaveTextContent('No boards in this group yet.')
    await click('Rename group: Ops')
    const input = screen.getByRole('textbox', { name: 'Group name' })
    await userEvent.clear(input)
    await userEvent.type(input, 'Operations{Enter}')
    expect(p.onRenameGroup).toHaveBeenCalledWith('g1', 'Operations')
    await click('Delete group: Empty')
    expect(p.onDeleteGroup).not.toHaveBeenCalled()
    await click('Delete group: Empty')
    expect(p.onDeleteGroup).toHaveBeenCalledWith('g2')
  })
})
