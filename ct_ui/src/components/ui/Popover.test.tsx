import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { Popover } from './Popover'

describe('Popover', () => {
  it('closes on outside mousedown', () => {
    const onClose = vi.fn()
    render(
      <div>
        <button data-testid="outside">outside</button>
        <Popover onClose={onClose} className="menu-pop"><button>item</button></Popover>
      </div>
    )
    fireEvent.mouseDown(screen.getByTestId('outside'))
    expect(onClose).toHaveBeenCalledOnce()
  })
  it('does NOT close on mousedown inside the panel', () => {
    const onClose = vi.fn()
    render(<Popover onClose={onClose}><button>item</button></Popover>)
    fireEvent.mouseDown(screen.getByText('item'))
    expect(onClose).not.toHaveBeenCalled()
  })
  it('closes on Escape', () => {
    const onClose = vi.fn()
    render(<Popover onClose={onClose}><button>item</button></Popover>)
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(onClose).toHaveBeenCalledOnce()
  })
})
