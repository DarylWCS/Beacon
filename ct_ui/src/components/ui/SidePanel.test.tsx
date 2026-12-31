import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { SidePanel } from './SidePanel'

const narrow = (matches: boolean) => vi.stubGlobal('matchMedia', () => ({ matches, addEventListener: vi.fn(), removeEventListener: vi.fn() }))
afterEach(() => { Reflect.deleteProperty(window, 'matchMedia') })

describe('SidePanel', () => {
  it('is a named column beside the page, open or not', () => {
    narrow(false)
    render(<SidePanel label="New rule" onClose={vi.fn()}>body</SidePanel>)
    expect(screen.getByRole('complementary', { name: 'New rule' })).toHaveTextContent('body')
    expect(screen.queryByRole('dialog')).toBeNull()
  })
  it('is a drawer on a narrow page, only while open', async () => {
    narrow(true)
    const onClose = vi.fn()
    const { rerender } = render(<SidePanel label="New rule" onClose={onClose}>body</SidePanel>)
    expect(screen.queryByText('body')).toBeNull()
    rerender(<SidePanel label="New rule" open onClose={onClose}>body</SidePanel>)
    expect(screen.getByRole('dialog', { name: 'New rule' })).toHaveClass('drawer-wash')
    await userEvent.click(screen.getByRole('button', { name: 'Close' }))
    expect(onClose).toHaveBeenCalledOnce()
  })
  it('stays in a narrow page when it cannot be closed', () => {
    narrow(true)
    render(<SidePanel label="On track">body</SidePanel>)
    expect(screen.getByRole('complementary', { name: 'On track' })).toBeInTheDocument()
  })
})
