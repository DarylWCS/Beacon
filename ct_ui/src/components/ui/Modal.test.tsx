import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { Modal } from './Modal'

describe('Modal', () => {
  it('renders nothing when closed', () => {
    const { container } = render(<Modal open={false} onClose={() => {}} title="x">body</Modal>)
    expect(container).toBeEmptyDOMElement()
  })
  it('is a labelled modal dialog when open', () => {
    render(<Modal open onClose={() => {}} title="On-time delivery"><div>body</div></Modal>)
    const dialog = screen.getByRole('dialog')
    expect(dialog).toHaveAttribute('aria-modal', 'true')
    expect(dialog).toHaveAccessibleName('On-time delivery')
  })
  it('closes on Escape and on scrim click', () => {
    const onClose = vi.fn()
    const { container } = render(<Modal open onClose={onClose} title="x">body</Modal>)
    fireEvent.keyDown(document, { key: 'Escape' })
    fireEvent.click(container.querySelector('.modal-scrim')!)
    expect(onClose).toHaveBeenCalledTimes(2)
  })
  it('does not close when the card itself is clicked', () => {
    const onClose = vi.fn()
    render(<Modal open onClose={onClose} title="x"><div>inner</div></Modal>)
    fireEvent.click(screen.getByText('inner'))
    expect(onClose).not.toHaveBeenCalled()
  })
})
