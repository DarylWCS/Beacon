import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import type { ReactNode } from 'react'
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
    const { container } = render(<AppShell {...props()}>{() => <div>BOARD-CONTENT</div>}</AppShell>)
    expect(screen.getByText('Beacon')).toBeInTheDocument()
    expect(screen.getByText('Ops')).toBeInTheDocument()
    expect(screen.getByText('BOARD-CONTENT')).toBeInTheDocument()
    expect(screen.getByText('Beacon Assistant')).toBeInTheDocument()
    expect(container.querySelector('.app-shell')).toHaveAttribute('data-chatside', 'right')
    expect(container.querySelector('.app-shell')).not.toHaveAttribute('data-dotgrid')
  })
  it('hides the chat dock when chat_open is false', () => {
    render(<AppShell {...props({ prefs: { ...PREFS, chat_open: false } })}>{() => <div />}</AppShell>)
    expect(screen.queryByText('Beacon Assistant')).not.toBeInTheDocument()
  })
  it('hiding the assistant persists chat_open=false', async () => {
    const p = props()
    render(<AppShell {...p}>{() => <div />}</AppShell>)
    await userEvent.click(screen.getByRole('button', { name: 'Hide assistant' }))
    expect(p.onPrefChange).toHaveBeenCalledWith({ chat_open: false })
  })
  it('does not dock the chat beside the Chat page', () => {
    render(<AppShell {...props({ activeId: '__chat__' })}>{() => <div />}</AppShell>)
    expect(screen.queryByText('Beacon Assistant')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Chat' })).toHaveAttribute('aria-current', 'page')
  })
  it('toggling the rail persists rail_open=false', async () => {
    const p = props()
    render(<AppShell {...p}>{() => <div />}</AppShell>)
    await userEvent.click(screen.getByRole('button', { name: 'Board list' }))
    expect(p.onPrefChange).toHaveBeenCalledWith({ rail_open: false })
  })
  it('gives the page a search box that opens the chat with the cursor in it', async () => {
    const page = (search: ReactNode) => <div>{search}</div>
    const p = props({ prefs: { ...PREFS, chat_open: false }, chatPanel: <textarea id="chat-composer" /> })
    const { rerender } = render(<AppShell {...p}>{page}</AppShell>)
    await userEvent.click(screen.getByRole('button', { name: 'Search or ask Beacon' }))
    expect(p.onPrefChange).toHaveBeenCalledWith({ chat_open: true })
    rerender(<AppShell {...p} prefs={PREFS}>{page}</AppShell>)
    expect(screen.getByRole('textbox')).toHaveFocus()
  })
  it('renders the chatPanel slot inside the dock when chat_open', () => {
    render(<AppShell {...props({ chatPanel: <div>CHAT-BODY</div> })}>{() => <div />}</AppShell>)
    expect(screen.getByText('CHAT-BODY')).toBeInTheDocument()
  })
})
