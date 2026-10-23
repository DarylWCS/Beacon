import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { TopNav } from './TopNav'
import type { Prefs } from '../../types/board'

const PREFS: Prefs = { theme: 'calm', accent: 'oklch(0.58 0.15 252)', density: 'comfortable', chat_side: 'right', rail_open: true, chat_open: true, dotgrid: false }

function props(over = {}) {
  return { prefs: PREFS, onPrefChange: vi.fn(), onToggleRail: vi.fn(), onToggleChat: vi.fn(), onOpenChat: vi.fn(), chatOpen: true, ...over }
}

describe('TopNav', () => {
  it('renders the brand, command bar, and avatar', () => {
    render(<TopNav {...props()} />)
    expect(screen.getByText('Beacon')).toBeInTheDocument()
    expect(screen.getByText('Search or ask Beacon')).toBeInTheDocument()
    expect(screen.getByText('MO')).toBeInTheDocument()
  })
  it('toggles the rail and the assistant', async () => {
    const p = props()
    render(<TopNav {...p} />)
    await userEvent.click(screen.getByRole('button', { name: 'Toggle boards' }))
    expect(p.onToggleRail).toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: /Assistant/ }))
    expect(p.onToggleChat).toHaveBeenCalled()
  })
  it('marks the assistant toggle on when chat is open', () => {
    render(<TopNav {...props({ chatOpen: true })} />)
    expect(screen.getByRole('button', { name: /Assistant/ })).toHaveClass('on')
  })
  it('opens the Settings popover from the settings button', async () => {
    render(<TopNav {...props()} />)
    expect(screen.queryByRole('switch', { name: /dotted grid/i })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Settings' }))
    expect(screen.getByRole('switch', { name: /dotted grid/i })).toBeInTheDocument()
  })
  it('renders the alerts slot', () => {
    render(<TopNav {...props({ alertsSlot: <button>BELL</button> })} />)
    expect(screen.getByText('BELL')).toBeInTheDocument()
  })
})
