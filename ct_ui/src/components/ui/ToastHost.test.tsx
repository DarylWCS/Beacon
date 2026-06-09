import { describe, it, expect, beforeEach } from 'vitest'
import { render, screen, act } from '@testing-library/react'
import { ToastHost } from './ToastHost'
import { useToastStore } from '../../store/toast'

describe('ToastHost', () => {
  beforeEach(() => { useToastStore.setState({ toasts: [] }) })
  it('renders pushed toasts in an aria-live region', () => {
    render(<ToastHost />)
    act(() => { useToastStore.setState({ toasts: [{ id: 1, msg: 'Card added', kind: 'ok' }] }) })
    const msg = screen.getByText('Card added')
    expect(msg).toBeInTheDocument()
    expect(msg.closest('.toast-stack')).toHaveAttribute('aria-live', 'polite')
  })
})
