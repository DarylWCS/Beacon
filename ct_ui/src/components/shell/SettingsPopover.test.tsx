import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { SettingsPopover } from './SettingsPopover'
import type { Prefs } from '../../types/board'

const PREFS: Prefs = { theme: 'calm', accent: 'oklch(0.58 0.15 252)', density: 'comfortable', chat_side: 'right', rail_open: true, chat_open: true, dotgrid: false }

describe('SettingsPopover', () => {
  it('marks the current theme/density/chat-side as active', () => {
    render(<SettingsPopover prefs={PREFS} onChange={vi.fn()} onClose={vi.fn()} />)
    expect(screen.getByRole('button', { name: 'calm' })).toHaveClass('on')
    expect(screen.getByRole('button', { name: 'comfortable' })).toHaveClass('on')
    expect(screen.getByRole('button', { name: 'right' })).toHaveClass('on')
  })
  it('emits a patch when a theme option is chosen', async () => {
    const onChange = vi.fn()
    render(<SettingsPopover prefs={PREFS} onChange={onChange} onClose={vi.fn()} />)
    await userEvent.click(screen.getByRole('button', { name: 'precise' }))
    expect(onChange).toHaveBeenCalledWith({ theme: 'precise' })
  })
  it('emits accent + dot-grid patches', async () => {
    const onChange = vi.fn()
    render(<SettingsPopover prefs={PREFS} onChange={onChange} onClose={vi.fn()} />)
    const swatches = screen.getAllByLabelText(/accent/i)
    await userEvent.click(swatches[1])
    expect(onChange).toHaveBeenCalledWith({ accent: 'oklch(0.55 0.13 215)' })
    await userEvent.click(screen.getByRole('switch', { name: /dotted grid/i }))
    expect(onChange).toHaveBeenCalledWith({ dotgrid: true })
  })
})
