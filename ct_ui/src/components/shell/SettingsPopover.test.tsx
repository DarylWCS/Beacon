import { describe, it, expect, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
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
  it('saves a preset colour and marks it, taking an old stored value as the default', async () => {
    const onChange = vi.fn()
    render(<SettingsPopover prefs={PREFS} onChange={onChange} onClose={vi.fn()} />)
    expect(screen.getByRole('button', { name: 'Indigo' })).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(screen.getByRole('button', { name: 'Teal' }))
    expect(onChange).toHaveBeenCalledWith({ accent: '#0D827E' })
  })
  it('saves a dragged custom colour once, and does not lose it when closed', () => {
    const onChange = vi.fn()
    const { unmount } = render(<SettingsPopover prefs={PREFS} onChange={onChange} onClose={vi.fn()} />)
    const input = screen.getByLabelText('Custom colour')
    fireEvent.change(input, { target: { value: '#112233' } })
    fireEvent.change(input, { target: { value: '#223344' } })
    expect(document.documentElement.style.getPropertyValue('--accent')).toBe('#223344')
    expect(onChange).not.toHaveBeenCalled()
    unmount()
    expect(onChange.mock.calls).toEqual([[{ accent: '#223344' }]])
  })
  it('notes a custom colour close to red or amber, not a preset', () => {
    const at = (accent: string) => <SettingsPopover prefs={{ ...PREFS, accent }} onChange={vi.fn()} onClose={vi.fn()} />
    const { rerender } = render(at('#D0362D'))
    expect(screen.getByRole('status')).toHaveTextContent(/look like warnings/)
    rerender(at('#E5700F'))
    expect(screen.queryByRole('status')).toBeNull()
    rerender(at('#227744'))
    expect(screen.queryByRole('status')).toBeNull()
  })
  it('offers no theme or dot grid', () => {
    render(<SettingsPopover prefs={PREFS} onChange={vi.fn()} onClose={vi.fn()} />)
    expect(screen.queryByRole('button', { name: 'precise' })).toBeNull()
    expect(screen.queryByRole('switch')).toBeNull()
  })
})
