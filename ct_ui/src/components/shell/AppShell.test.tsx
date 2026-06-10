import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AppShell } from './AppShell'
import type { Board, Prefs } from '../../types/board'

const BOARDS: Board[] = [{ id: 'b1', name: 'Ops', icon: 'home', position: 0, cards: [] }]
const PREFS: Prefs = { theme: 'calm', accent: 'oklch(0.58 0.15 252)', density: 'comfortable', chat_side: 'right', rail_open: true, chat_open: true, dotgrid: false }

function props(over = {}) {
  return { boards: BOARDS, activeId: 'b1', prefs: PREFS, onSelectBoard: vi.fn(), onNewBoard: vi.fn(), onPrefChange: vi.fn(), ...over }
}

describe('AppShell', () => {
  it('renders nav, rail, the board children, and the chat dock when chat_open', () => {
    const { container } = render(<AppShell {...props()}><div>BOARD-CONTENT</div></AppShell>)
    expect(screen.getByAltText('Beacon')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Ops/ })).toBeInTheDocument()
    expect(screen.getByText('BOARD-CONTENT')).toBeInTheDocument()
    expect(screen.getByText('Beacon Assistant')).toBeInTheDocument()
    expect(container.querySelector('.app-shell')).toHaveAttribute('data-chatside', 'right')
    expect(container.querySelector('.app-shell')).toHaveAttribute('data-dotgrid', 'false')
  })
  it('hides the chat dock when chat_open is false', () => {
    render(<AppShell {...props({ prefs: { ...PREFS, chat_open: false } })}><div /></AppShell>)
    expect(screen.queryByText('Beacon Assistant')).not.toBeInTheDocument()
  })
  it('toggling the assistant persists chat_open=false', async () => {
    const p = props()
    render(<AppShell {...p}><div /></AppShell>)
    await userEvent.click(screen.getByRole('button', { name: /Assistant/ }))
    expect(p.onPrefChange).toHaveBeenCalledWith({ chat_open: false })
  })
  it('toggling the rail persists rail_open=false', async () => {
    const p = props()
    render(<AppShell {...p}><div /></AppShell>)
    await userEvent.click(screen.getByRole('button', { name: 'Toggle boards' }))
    expect(p.onPrefChange).toHaveBeenCalledWith({ rail_open: false })
  })
  it('renders the chatPanel slot inside the dock when chat_open', () => {
    render(<AppShell {...props({ chatPanel: <div>CHAT-BODY</div> })}><div /></AppShell>)
    expect(screen.getByText('CHAT-BODY')).toBeInTheDocument()
  })
})
