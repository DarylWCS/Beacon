import { describe, it, expect, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { LeftRail } from './LeftRail'
import type { Prefs } from '../../types/board'

const PREFS: Prefs = { theme: 'calm', accent: '#1D4ED8', density: 'comfortable', chat_side: 'right', rail_open: true, chat_open: false, dotgrid: false }

function props(over = {}) {
  return { page: null as string | null, prefs: PREFS, onPrefChange: vi.fn(), onOpen: vi.fn(), ...over }
}
const item = (name: string | RegExp) => screen.getByRole('button', { name })

describe('LeftRail', () => {
  it('has the five pages in order, then the settings', () => {
    render(<LeftRail {...props()} />)
    const buttons = within(screen.getByRole('navigation', { name: 'Main' })).getAllByRole('button')
    expect(buttons.map((b) => b.textContent)).toEqual(['Briefing', 'Boards', 'Chat', 'Alerts', 'AI rules', 'MO'])
  })

  it('marks only the open page, and Boards when a board is open', () => {
    const { rerender } = render(<LeftRail {...props()} />)
    const current = () => screen.getAllByRole('button').filter((b) => b.getAttribute('aria-current') === 'page').map((b) => b.textContent)
    expect(current()).toEqual(['Boards'])
    rerender(<LeftRail {...props({ page: '__alerts__' })} />)
    expect(current()).toEqual(['Alerts'])
  })

  it('opens pages, and Boards as no page', async () => {
    const p = props({ page: '__alerts__' })
    render(<LeftRail {...p} />)
    await userEvent.click(item('Boards'))
    await userEvent.click(item('Chat'))
    await userEvent.click(item('Alerts'))
    await userEvent.click(item('AI rules'))
    expect(p.onOpen.mock.calls).toEqual([[null], ['__chat__'], ['__alerts__'], ['__rules__']])
  })

  it('shows the unread count in the Alerts label, and says it in full', () => {
    const { rerender } = render(<LeftRail {...props({ alertsUnread: 3 })} />)
    expect(item('Alerts, 3 unread')).toHaveTextContent('Alerts · 3')
    rerender(<LeftRail {...props({ alertsUnread: 0 })} />)
    expect(item('Alerts')).toHaveTextContent(/^Alerts$/)
  })

  it('opens the settings from the initials', async () => {
    const p = props()
    render(<LeftRail {...p} />)
    expect(screen.queryByRole('dialog')).toBeNull()
    await userEvent.click(item('Settings'))
    await userEvent.click(item('compact'))
    expect(p.onPrefChange).toHaveBeenCalledWith({ density: 'compact' })
  })
})
