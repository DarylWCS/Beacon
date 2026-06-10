import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ChatPanel } from './ChatPanel'
import type { ChatMessage } from '../../types/chat'

describe('ChatPanel', () => {
  it('shows the empty state and starter chips when there are no messages', () => {
    render(<ChatPanel messages={[]} busy={false} onSend={vi.fn()} />)
    expect(screen.getByText('Ask for anything operational')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'On-time delivery KPI' })).toBeInTheDocument()
  })
  it('sends a starter chip', async () => {
    const onSend = vi.fn()
    render(<ChatPanel messages={[]} busy={false} onSend={onSend} />)
    await userEvent.click(screen.getByRole('button', { name: 'Top SKUs table' }))
    expect(onSend).toHaveBeenCalledWith('Top SKUs table')
  })
  it('renders user and assistant messages, the added-board chip, and suggestion chips', () => {
    const messages: ChatMessage[] = [
      { role: 'user', text: 'on-time delivery' },
      { role: 'assistant', text: 'Done — added the card', cardTitle: 'On-time delivery', cardIcon: 'kpi' },
      { role: 'assistant', text: 'Try one of these', chips: ['Revenue trend chart'] },
    ]
    render(<ChatPanel messages={messages} busy={false} onSend={vi.fn()} />)
    expect(screen.getByText('on-time delivery')).toBeInTheDocument()
    expect(screen.getByText('Done — added the card')).toBeInTheDocument()
    expect(screen.getByText('Added to board')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Revenue trend chart' })).toBeInTheDocument()
  })
  it('types and sends on Enter, and the send button is disabled when empty', async () => {
    const onSend = vi.fn()
    render(<ChatPanel messages={[{ role: 'user', text: 'x' }]} busy={false} onSend={onSend} />)
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled()
    const box = screen.getByPlaceholderText(/Ask Beacon/)
    await userEvent.type(box, 'fill rate{Enter}')
    expect(onSend).toHaveBeenCalledWith('fill rate')
  })
  it('renders bouncing dots while busy', () => {
    const { container } = render(<ChatPanel messages={[{ role: 'user', text: 'x' }]} busy onSend={vi.fn()} />)
    expect(container.querySelector('.dots')).toBeInTheDocument()
  })
})
