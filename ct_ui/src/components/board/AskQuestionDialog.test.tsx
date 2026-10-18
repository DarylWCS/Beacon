import { describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor } from '@testing-library/react'
import { renderWithClient } from '../../test/queryWrapper'
import { AskQuestionDialog } from './AskQuestionDialog'
import type { insightApi } from '../../api/insight'
import type { Card } from '../../types/card'

const CARD: Card = { id: 'c1', key: 'blank_insight', type: 'insight', title: 'New question', span: 2,
  position: 0, data: {}, insight_binding: null }

function fakeApi() {
  return {
    setQuestion: vi.fn().mockResolvedValue({}),
    plan: vi.fn((_id, _scope, onEvent) => {
      onEvent({ type: 'step', data: { id: 't1', label: 'Saved the plan', status: 'done' } })
      onEvent({ type: 'result', data: { status: 'unknown', headline: 'All quiet.', findings: [],
        risks: [], checked: [], computed_at: '2026-10-18T10:00:00Z' } })
      return { abort: vi.fn(), done: Promise.resolve() }
    }),
    run: vi.fn(), runs: vi.fn(), runDetail: vi.fn(),
  } as unknown as typeof insightApi
}

describe('AskQuestionDialog', () => {
  it('cancelling a new card deletes it', () => {
    const onDelete = vi.fn(); const onClose = vi.fn()
    renderWithClient(<AskQuestionDialog card={CARD} isNew onClose={onClose} onDelete={onDelete} api={fakeApi()} />)
    fireEvent.click(screen.getByText('Cancel'))
    expect(onDelete).toHaveBeenCalled()
    expect(onClose).toHaveBeenCalled()
  })

  it('plans the question, shows the first answer, and Save keeps the card', async () => {
    const api = fakeApi(); const onDelete = vi.fn(); const onClose = vi.fn()
    renderWithClient(<AskQuestionDialog card={CARD} isNew onClose={onClose} onDelete={onDelete} api={api} />)
    fireEvent.change(screen.getByLabelText('Question'), { target: { value: 'Are there any problems in receiving?' } })
    expect((screen.getByLabelText('Title') as HTMLInputElement).value).toBe('Are there any problems in receiving?')
    fireEvent.click(screen.getByText('Plan'))
    await waitFor(() => expect(screen.getByText('All quiet.')).toBeInTheDocument())
    expect(api.setQuestion).toHaveBeenCalledWith('c1', expect.objectContaining({
      question: 'Are there any problems in receiving?', max_age_s: 900 }))
    fireEvent.click(screen.getByText('Save'))
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(onDelete).not.toHaveBeenCalled()
  })
})
