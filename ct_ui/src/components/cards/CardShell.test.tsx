import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { CardShell } from './CardShell'
import { useToastStore } from '../../store/toast'
import type { Card } from '../../types/card'

const CARD: Card = {
  id: 'kpi-1', key: 'otd', type: 'kpi', title: 'On-time delivery', subtitle: 'last 14d', span: 1, position: 0,
  data: { value: '94.2', unit: '%', delta: 1.8, deltaLabel: 'vs last wk', spark: [1, 2, 3], good: 'up', foot: '12,840 shipments' },
}

beforeEach(() => useToastStore.setState({ toasts: [] }))

function noop() {}

describe('CardShell', () => {
  it('renders the title, subtitle, type-icon chip, drag handle, and body', () => {
    const { container } = render(<CardShell card={CARD} onExpand={noop} onDuplicate={noop} onRemove={noop} />)
    expect(screen.getByRole('heading', { name: 'On-time delivery' })).toBeInTheDocument()
    expect(screen.getByText('last 14d')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Drag to reorder' })).toBeInTheDocument()
    expect(container.querySelector('.card-type-chip')).toBeInTheDocument()
    expect(screen.getByText('94.2')).toBeInTheDocument()
  })
  it('opens the ⋯ menu and fires action callbacks', async () => {
    const onExpand = vi.fn(), onDuplicate = vi.fn(), onRemove = vi.fn()
    render(<CardShell card={CARD} onExpand={onExpand} onDuplicate={onDuplicate} onRemove={onRemove} />)
    await userEvent.click(screen.getByRole('button', { name: 'Card options' }))
    await userEvent.click(screen.getByRole('button', { name: /Open fullscreen/ }))
    expect(onExpand).toHaveBeenCalledOnce()
    await userEvent.click(screen.getByRole('button', { name: 'Card options' }))
    await userEvent.click(screen.getByRole('button', { name: /Remove/ }))
    expect(onRemove).toHaveBeenCalledOnce()
  })
  it('default Refresh action toasts', async () => {
    render(<CardShell card={CARD} onExpand={noop} onDuplicate={noop} onRemove={noop} />)
    await userEvent.click(screen.getByRole('button', { name: 'Card options' }))
    await userEvent.click(screen.getByRole('button', { name: /Refresh data/ }))
    expect(useToastStore.getState().toasts.at(-1)?.msg).toMatch(/Refreshed/)
  })
  it('shows the AI badge only when aiBadge is set', () => {
    const { rerender } = render(<CardShell card={CARD} onExpand={noop} onDuplicate={noop} onRemove={noop} />)
    expect(screen.queryByText('AI')).not.toBeInTheDocument()
    rerender(<CardShell card={CARD} aiBadge onExpand={noop} onDuplicate={noop} onRemove={noop} />)
    expect(screen.getByText('AI')).toBeInTheDocument()
  })
})
