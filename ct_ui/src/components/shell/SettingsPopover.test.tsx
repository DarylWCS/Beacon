import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { SettingsPopover } from './SettingsPopover'
import type { Prefs } from '../../types/board'

const PREFS: Prefs = { theme: 'calm', accent: 'oklch(0.58 0.15 252)', density: 'comfortable', chat_side: 'right', rail_open: true, chat_open: true, dotgrid: false }

describe('SettingsPopover', () => {
  it('marks the current density and chat side as active', () => {
    render(<SettingsPopover prefs={PREFS} onChange={vi.fn()} onClose={vi.fn()} />)
    expect(screen.getByRole('button', { name: 'comfortable' })).toHaveClass('on')
    expect(screen.getByRole('button', { name: 'right' })).toHaveClass('on')
  })
  it('emits a patch when an option is chosen', async () => {
    const onChange = vi.fn()
    render(<SettingsPopover prefs={PREFS} onChange={onChange} onClose={vi.fn()} />)
    await userEvent.click(screen.getByRole('button', { name: 'compact' }))
    expect(onChange).toHaveBeenCalledWith({ density: 'compact' })
  })
  it('offers no theme, accent or dot grid', () => {
    render(<SettingsPopover prefs={PREFS} onChange={vi.fn()} onClose={vi.fn()} />)
    expect(screen.queryByRole('button', { name: 'precise' })).toBeNull()
    expect(screen.queryByLabelText(/accent/i)).toBeNull()
    expect(screen.queryByRole('switch')).toBeNull()
  })
})
