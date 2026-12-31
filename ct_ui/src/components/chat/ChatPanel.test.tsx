import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactElement } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { ChatPanel } from './ChatPanel'
import type { ChatMessage } from '../../types/chat'

vi.mock('../../api/assistant', () => ({
  assistantApi: {
    getSuggestions: vi.fn().mockResolvedValue({
      suggestions: ['How many tasks are there by status?', 'What does PR mean?'],
    }),
  },
}))

function draw(ui: ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>)
}

describe('ChatPanel', () => {
  it('shows the empty state', () => {
    draw(<ChatPanel messages={[]} busy={false} onSend={vi.fn()} />)
    expect(screen.getByText('Ask about your operation')).toBeInTheDocument()
  })

  it('offers starter chips built from real config', async () => {
    const onSend = vi.fn()
    draw(<ChatPanel messages={[]} busy={false} onSend={onSend} />)
    const chip = await screen.findByRole('button', { name: 'What does PR mean?' })
    await userEvent.click(chip)
    expect(onSend).toHaveBeenCalledWith('What does PR mean?')
  })

  it('renders user and assistant messages and the added-card chip', () => {
    const messages: ChatMessage[] = [
      { role: 'user', text: 'tasks by status' },
      { role: 'assistant', text: 'Most are complete.', cardTitle: 'Tasks by status', cardIcon: 'bar' },
    ]
    draw(<ChatPanel messages={messages} busy={false} onSend={vi.fn()} />)
    expect(screen.getByText('tasks by status')).toBeInTheDocument()
    expect(screen.getByText('Most are complete.')).toBeInTheDocument()
    expect(screen.getByText('Added to board')).toBeInTheDocument()
  })

  it('renders real tool steps with their status', () => {
    const messages: ChatMessage[] = [{
      role: 'assistant',
      steps: [
        { id: 't1', label: 'Looked up ct_master.v_scwt_task', status: 'done' },
        { id: 't2', label: 'Ran a query', status: 'running' },
      ],
    }]
    const { container } = draw(<ChatPanel messages={messages} busy onSend={vi.fn()} />)
    expect(screen.getByText('Looked up ct_master.v_scwt_task')).toBeInTheDocument()
    expect(container.querySelector('.chat-step.done')).toBeTruthy()
    expect(container.querySelector('.chat-step.running')).toBeTruthy()
  })

  it('sums the steps up in a line once there is an answer, and opens them', async () => {
    const step = (id: string, label: string) => ({ id, label, status: 'done' as const })
    draw(<ChatPanel busy={false} onSend={vi.fn()} messages={[{
      role: 'assistant', text: 'Fill rate fell to **97.6%**.\n\nShort-picks in aisle 12 are the cause.', sql: [{ sql: 'SELECT 1' }],
      steps: [step('1', 'Previewed fill_rate over 14d'), step('2', 'Previewed scratches over 14d'), step('3', 'Ran a query')],
    }]} />)
    expect(screen.queryByText('Ran a query')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Beacon · ran 2 measures and 1 query' }))
    expect(screen.getByText('Ran a query')).toBeInTheDocument()
    expect(screen.getByText('97.6%').closest('p')).toHaveClass('statement')
    expect(screen.getByText(/aisle 12/).closest('p')).not.toHaveClass('statement')
  })

  it('says how long an answer took once it has arrived', () => {
    const now = vi.spyOn(performance, 'now').mockReturnValue(1000)
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const ui = (streaming: boolean) => (
      <QueryClientProvider client={qc}>
        <ChatPanel messages={[{ role: 'assistant', text: 'Yes.', streaming }]} busy={streaming} onSend={vi.fn()} />
      </QueryClientProvider>
    )
    const { rerender } = render(ui(true))
    expect(screen.getByText('Beacon')).toBeInTheDocument()
    now.mockReturnValue(4100)
    rerender(ui(false))
    expect(screen.getByText('Beacon · 3.1 s')).toBeInTheDocument()
    now.mockRestore()
  })

  it('shows the query behind an answer, collapsed', async () => {
    const messages: ChatMessage[] = [{
      role: 'assistant',
      text: '220,353 tasks.',
      sql: [{ sql: 'SELECT count() FROM ct_master.v_scwt_task', rows: 1, ms: 7 }],
    }]
    draw(<ChatPanel messages={messages} busy={false} onSend={vi.fn()} />)
    expect(screen.queryByText(/SELECT count/)).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Show the SQL' }))
    expect(screen.getByText(/SELECT count\(\) FROM ct_master\.v_scwt_task/)).toBeInTheDocument()
  })

  it('offers to add only the latest answer that came from a query', async () => {
    const onSend = vi.fn()
    const answer: ChatMessage = { role: 'assistant', text: '220,353 tasks.', sql: [{ sql: 'SELECT 1' }, { sql: 'SELECT 2' }] }
    draw(<ChatPanel messages={[answer, { role: 'user', text: 'and?' }, answer]} busy={false} onSend={onSend} />)
    expect(screen.getAllByRole('button', { name: 'Show the SQL' })).toHaveLength(2)
    await userEvent.click(screen.getByRole('button', { name: 'Add as card' }))
    expect(onSend).toHaveBeenCalledWith('Add that answer to this board as a card.')
  })

  it.each([
    ['no query behind it', { text: 'PR means planned receipt.' }],
    ['a card already', { text: 'Done.', sql: [{ sql: 'SELECT 1' }], cardTitle: 'Tasks' }],
  ])('does not offer to add an answer with %s', (_why, extra) => {
    draw(<ChatPanel messages={[{ role: 'assistant', ...extra }]} busy={false} onSend={vi.fn()} />)
    expect(screen.queryByRole('button', { name: 'Add as card' })).toBeNull()
  })

  it('renders markdown in the reply', () => {
    const messages: ChatMessage[] = [{ role: 'assistant', text: 'There are **220,353** rows.' }]
    const { container } = draw(<ChatPanel messages={messages} busy={false} onSend={vi.fn()} />)
    expect(container.querySelector('strong')?.textContent).toBe('220,353')
  })

  it.each([
    ['provider', 'The assistant is not configured yet.'],
    ['refusal', 'I was not able to answer that one.'],
    ['max_tokens', 'That answer got too long. Try asking for a narrower slice.'],
    ['network', 'I lost the connection.'],
  ])('shows its own message for a %s error', (kind, copy) => {
    const messages: ChatMessage[] = [{
      role: 'assistant',
      error: { kind: kind as never, message: 'detail from the server' },
    }]
    draw(<ChatPanel messages={messages} busy={false} onSend={vi.fn()} />)
    expect(screen.getByText(copy)).toBeInTheDocument()
    expect(screen.getByText('detail from the server')).toBeInTheDocument()
  })

  it('sends on Enter and disables send when empty', async () => {
    const onSend = vi.fn()
    draw(<ChatPanel messages={[{ role: 'user', text: 'x' }]} busy={false} onSend={onSend} />)
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled()
    await userEvent.type(screen.getByPlaceholderText('Ask a follow-up'), 'fill rate{Enter}')
    expect(onSend).toHaveBeenCalledWith('fill rate')
  })

  it('offers stop while a turn is streaming', async () => {
    const onStop = vi.fn()
    draw(<ChatPanel messages={[{ role: 'user', text: 'x' }]} busy onSend={vi.fn()} onStop={onStop} />)
    await userEvent.click(screen.getByRole('button', { name: 'Stop' }))
    expect(onStop).toHaveBeenCalled()
  })

  it('shows dots only before anything has arrived', () => {
    const { container: waiting } = draw(
      <ChatPanel messages={[{ role: 'assistant', streaming: true, steps: [] }]} busy onSend={vi.fn()} />)
    expect(waiting.querySelector('.dots')).toBeInTheDocument()

    const { container: started } = draw(
      <ChatPanel messages={[{ role: 'assistant', streaming: true, text: 'Working' }]} busy onSend={vi.fn()} />)
    expect(started.querySelector('.dots')).toBeNull()
    expect(started.querySelector('.caret')).toBeInTheDocument()
  })

  it('offers a new conversation once there is history', async () => {
    const onNew = vi.fn()
    draw(<ChatPanel messages={[{ role: 'user', text: 'x' }]} busy={false} onSend={vi.fn()} onNew={onNew} />)
    await userEvent.click(screen.getByRole('button', { name: /New chat/ }))
    expect(onNew).toHaveBeenCalled()
  })
})
