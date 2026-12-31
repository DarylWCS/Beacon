import { describe, it, expect, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AppShell } from './AppShell'
import type { Prefs } from '../../types/board'

// chat_open is still stored by the API; the docked chat it opened is gone
const PREFS: Prefs = { theme: 'calm', accent: '#1D4ED8', density: 'comfortable', chat_side: 'right', rail_open: true, chat_open: true, dotgrid: false }

describe('AppShell', () => {
  it('shows the page beside the menu, with no docked chat', () => {
    render(<AppShell page={null} prefs={PREFS} onPrefChange={vi.fn()} onOpen={vi.fn()}><div>PAGE</div></AppShell>)
    expect(screen.getByRole('img', { name: 'Beacon' })).toBeInTheDocument()
    expect(within(screen.getByRole('main')).getByText('PAGE')).toBeInTheDocument()
    expect(screen.queryByText('Beacon Assistant')).toBeNull()
  })
  it('passes the open page and the unread count to the menu', async () => {
    const onOpen = vi.fn()
    render(<AppShell page="__chat__" alertsUnread={2} prefs={PREFS} onPrefChange={vi.fn()} onOpen={onOpen}><div /></AppShell>)
    expect(screen.getByRole('button', { name: 'Chat' })).toHaveAttribute('aria-current', 'page')
    await userEvent.click(screen.getByRole('button', { name: 'Alerts, 2 unread' }))
    expect(onOpen).toHaveBeenCalledWith('__alerts__')
  })
})
