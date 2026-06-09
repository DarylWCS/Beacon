import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { Drawer } from './Drawer'

function open(onClose = vi.fn()) {
  render(
    <Drawer open onClose={onClose} title="Alert detail">
      <button>first</button>
      <button>last</button>
    </Drawer>
  )
  return onClose
}

describe('Drawer', () => {
  it('renders nothing when closed', () => {
    const { container } = render(<Drawer open={false} onClose={() => {}} title="x">body</Drawer>)
    expect(container).toBeEmptyDOMElement()
  })
  it('is a labelled modal dialog and moves focus inside on open', () => {
    open()
    const dialog = screen.getByRole('dialog')
    expect(dialog).toHaveAttribute('aria-modal', 'true')
    expect(dialog).toHaveAccessibleName('Alert detail')
    expect(dialog.contains(document.activeElement)).toBe(true)
  })
  it('closes on Escape', () => {
    const onClose = open()
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(onClose).toHaveBeenCalledOnce()
  })
  it('closes on scrim click', () => {
    const onClose = vi.fn()
    const { container } = render(<Drawer open onClose={onClose} title="x">body</Drawer>)
    fireEvent.click(container.querySelector('.drawer-scrim')!)
    expect(onClose).toHaveBeenCalledOnce()
  })
  it('traps Tab from the last focusable back to the first (the Close button)', () => {
    open()
    // Close is the first focusable in DOM order (drawer head), then the two
    // content buttons — so Tab off the last wraps back to Close.
    const close = screen.getByRole('button', { name: 'Close' })
    const last = screen.getByRole('button', { name: 'last' })
    last.focus()
    fireEvent.keyDown(document, { key: 'Tab' })
    expect(document.activeElement).toBe(close)
  })
  it('traps Shift+Tab from the first focusable to the last', () => {
    open()
    const close = screen.getByRole('button', { name: 'Close' })
    const last = screen.getByRole('button', { name: 'last' })
    close.focus()
    fireEvent.keyDown(document, { key: 'Tab', shiftKey: true })
    expect(document.activeElement).toBe(last)
  })
})
