import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ChatDock } from './ChatDock'

describe('ChatDock', () => {
  it('renders the assistant header and its body children', () => {
    render(<ChatDock onCollapse={vi.fn()}><div>PANEL-BODY</div></ChatDock>)
    expect(screen.getByText('Beacon Assistant')).toBeInTheDocument()
    expect(screen.getByText('PANEL-BODY')).toBeInTheDocument()
  })
  it('can be hidden, or opened as a page', async () => {
    const onCollapse = vi.fn()
    const onOpenPage = vi.fn()
    render(<ChatDock onCollapse={onCollapse} onOpenPage={onOpenPage} />)
    await userEvent.click(screen.getByRole('button', { name: 'Hide assistant' }))
    expect(onCollapse).toHaveBeenCalledOnce()
    await userEvent.click(screen.getByRole('button', { name: 'Open as a page' }))
    expect(onOpenPage).toHaveBeenCalledOnce()
  })
})
