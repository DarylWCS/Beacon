import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ChatDock } from './ChatDock'

describe('ChatDock', () => {
  it('renders the assistant header and a placeholder body', () => {
    render(<ChatDock side="right" onCollapse={vi.fn()} />)
    expect(screen.getByText('Atlas Assistant')).toBeInTheDocument()
    expect(screen.getByText(/later slice/i)).toBeInTheDocument()
  })
  it('collapses on the collapse button', async () => {
    const onCollapse = vi.fn()
    render(<ChatDock side="right" onCollapse={onCollapse} />)
    await userEvent.click(screen.getByRole('button', { name: 'Hide assistant' }))
    expect(onCollapse).toHaveBeenCalledOnce()
  })
})
