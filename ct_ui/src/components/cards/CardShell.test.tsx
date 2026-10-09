import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { CardShell } from './CardShell'
import { useToastStore } from '../../store/toast'
import type { Card } from '../../types/card'

const CARD: Card = {
  id: 'kpi-1', key: 'otd', type: 'kpi', title: 'On-time delivery', subtitle: 'last 14d', span: 1, position: 0,
  data: { value: '94.2', unit: '%', delta: 1.8, deltaLabel: 'vs last wk', spark: [1, 2, 3], good: 'up', foot: '12,840 shipments' },
}

beforeEach(() => useToastStore.setState({ toasts: [] }))

function noop() {}

function makeCard(overrides: Partial<Card> = {}): Card {
  return { ...CARD, ...overrides }
}

function renderShell(props: Partial<Parameters<typeof CardShell>[0]> & { card: Card }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <CardShell
        onExpand={noop} onDuplicate={noop} onRemove={noop}
        onConnect={noop} onDisconnect={noop}
        {...props}
      />
    </QueryClientProvider>
  )
}

describe('CardShell', () => {
  it('renders the title, subtitle, type-icon chip, drag handle, and body', () => {
    const { container } = renderShell({ card: CARD })
    expect(screen.getByRole('heading', { name: 'On-time delivery' })).toBeInTheDocument()
    expect(screen.getByText('last 14d')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Drag to reorder' })).toBeInTheDocument()
    expect(container.querySelector('.card-type-chip')).toBeInTheDocument()
    expect(screen.getByText('94.2')).toBeInTheDocument()
  })
  it('opens the ⋯ menu and fires action callbacks', async () => {
    const onExpand = vi.fn(), onDuplicate = vi.fn(), onRemove = vi.fn()
    renderShell({ card: CARD, onExpand, onDuplicate, onRemove })
    await userEvent.click(screen.getByRole('button', { name: 'Card options' }))
    await userEvent.click(screen.getByRole('button', { name: /Open fullscreen/ }))
    expect(onExpand).toHaveBeenCalledOnce()
    await userEvent.click(screen.getByRole('button', { name: 'Card options' }))
    await userEvent.click(screen.getByRole('button', { name: /Remove/ }))
    expect(onRemove).toHaveBeenCalledOnce()
  })
  it('default Refresh action toasts', async () => {
    renderShell({ card: CARD })
    await userEvent.click(screen.getByRole('button', { name: 'Card options' }))
    await userEvent.click(screen.getByRole('button', { name: /Refresh data/ }))
    expect(useToastStore.getState().toasts.at(-1)?.msg).toMatch(/Refreshed/)
  })
  it('shows the AI badge only when aiBadge is set', () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const { rerender } = render(
      <QueryClientProvider client={qc}>
        <CardShell card={CARD} onExpand={noop} onDuplicate={noop} onRemove={noop} onConnect={noop} onDisconnect={noop} />
      </QueryClientProvider>
    )
    expect(screen.queryByText('AI')).not.toBeInTheDocument()
    rerender(
      <QueryClientProvider client={qc}>
        <CardShell card={CARD} aiBadge onExpand={noop} onDuplicate={noop} onRemove={noop} onConnect={noop} onDisconnect={noop} />
      </QueryClientProvider>
    )
    expect(screen.getByText('AI')).toBeInTheDocument()
  })
  it('shows Connect when unbound', () => {
    renderShell({ card: makeCard({ metric_binding: undefined }) })
    fireEvent.click(screen.getByLabelText('Card options'))
    expect(screen.getByText('Connect to metric…')).toBeInTheDocument()
    expect(screen.queryByText('Disconnect')).toBeNull()
  })
  it('shows Edit and Disconnect when bound', () => {
    renderShell({ card: makeCard({ metric_binding: { metric_id: 'm', window: '24h', bucket: '1h' } }) })
    fireEvent.click(screen.getByLabelText('Card options'))
    expect(screen.getByText('Edit metric…')).toBeInTheDocument()
    expect(screen.getByText('Disconnect')).toBeInTheDocument()
  })

  it('sets the card width from the menu', () => {
    const onResize = vi.fn()
    renderShell({ card: makeCard({ span: 2 }), onResize })
    fireEvent.click(screen.getByRole('button', { name: 'Card options' }))
    expect(screen.getByRole('button', { name: 'Width 2 of 4' })).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(screen.getByRole('button', { name: 'Width 4 of 4' }))
    expect(onResize).toHaveBeenCalledWith(4)
  })
})
