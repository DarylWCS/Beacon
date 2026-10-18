import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { renderWithClient } from '../../test/queryWrapper'
import { insightApi } from '../../api/insight'
import { InsightCardLive } from './InsightCardLive'
import { InsightCard } from './InsightCard'
import { CardShell } from './CardShell'
import type { Card, InsightBinding } from '../../types/card'

function card(binding: Partial<InsightBinding>): Card {
  return { id: 'c1', key: 'ai_insight', type: 'insight', title: 'Picking watch', span: 2, position: 0,
    data: {}, insight_binding: { question: 'Is picking on plan?', max_age_s: 900, plan_status: 'none', ...binding } }
}

const idle = () => ({ abort: vi.fn(), done: Promise.resolve() })

afterEach(() => vi.restoreAllMocks())

describe('InsightCardLive', () => {
  it('plans a card the assistant made, once', async () => {
    const plan = vi.spyOn(insightApi, 'plan').mockImplementation(idle)
    renderWithClient(<InsightCardLive card={card({ auto_plan: true })} />)
    await waitFor(() => expect(plan).toHaveBeenCalledTimes(1))
    expect(plan.mock.calls[0][3]).toBe(false)
  })

  it('re-plans a failed card itself, marked as automatic', async () => {
    const plan = vi.spyOn(insightApi, 'plan').mockImplementation(idle)
    renderWithClient(<InsightCardLive card={card({ plan_status: 'failed', plan_error: 'Unknown table' })} />)
    await waitFor(() => expect(plan).toHaveBeenCalledTimes(1))
    expect(plan.mock.calls[0][3]).toBe(true)
  })

  it('does not plan a card nobody asked to plan', async () => {
    const plan = vi.spyOn(insightApi, 'plan').mockImplementation(idle)
    renderWithClient(<InsightCardLive card={card({})} />)
    await new Promise((r) => setTimeout(r, 20))
    expect(plan).not.toHaveBeenCalled()
  })
})

describe('InsightCard', () => {
  it('says when the daily allowance stopped a refresh', () => {
    render(<InsightCard binding={{ question: 'q', max_age_s: 900, plan_status: 'ok' }}
      result={{ status: 'green', headline: 'Fine.', findings: [], risks: [], checked: [],
        computed_at: '2026-10-18T10:00:00Z', cap_note: "Today's AI question allowance is used" }} />)
    expect(screen.getByText('Allowance used').getAttribute('title')).toContain('allowance')
  })
})

describe('CardShell on an AI question card', () => {
  it('offers run history and open in chat', () => {
    const onRunHistory = vi.fn(); const onOpenChat = vi.fn()
    renderWithClient(<CardShell card={card({ plan_status: 'ok' })} onExpand={vi.fn()} onDuplicate={vi.fn()}
      onRemove={vi.fn()} onConnect={vi.fn()} onDisconnect={vi.fn()}
      onRunHistory={onRunHistory} onOpenChat={onOpenChat} />)
    fireEvent.click(screen.getByLabelText('Card options'))
    fireEvent.click(screen.getByText('Open in chat'))
    expect(onOpenChat).toHaveBeenCalled()
    fireEvent.click(screen.getByLabelText('Card options'))
    fireEvent.click(screen.getByText('Run history'))
    expect(onRunHistory).toHaveBeenCalled()
  })
})
