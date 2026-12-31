import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { InsightCard } from './InsightCard'
import { StepTable } from './InsightEvidenceDrawer'
import type { InsightBinding, InsightResult } from '../../types/card'

const BINDING: InsightBinding = { question: 'How is picking going?', max_age_s: 900, plan_status: 'ok' }

const RESULT: InsightResult = {
  status: 'red',
  headline: 'Facility 2 is behind plan.',
  findings: [
    { text: 'Facility 2 has picked 61% of plan.', evidence: [{ step: 's1', rows: [1] }],
      figures: [{ label: 'Picked', value: '61%', verified: true },
                { label: 'Made up', value: '999', verified: false }] },
    { text: 'Facility 1 is on plan.', evidence: [], figures: [] },
  ],
  risks: [{ text: 'Shift ends in 2 hours.', severity: 'high', evidence: [] }],
  checked: [{ step: 's1', label: 'Picked vs plan', rows: 2, ms: 120 },
            { step: 's2', label: 'Scratches', rows: 0, ms: 50, error: 'timed out' }],
  computed_at: '2026-10-18T10:42:00Z',
}

describe('InsightCard', () => {
  it('draws the status, headline, findings, figures and risks', () => {
    render(<InsightCard result={RESULT} binding={BINDING} />)
    expect(screen.getByText('Red')).toBeInTheDocument()
    expect(screen.getByText('Facility 2 is behind plan.')).toBeInTheDocument()
    expect(screen.getByText('61%')).toBeInTheDocument()
    expect(screen.getByText('Shift ends in 2 hours.')).toBeInTheDocument()
    expect(screen.getByText(/Checked 2 sources \(1 failed\)/)).toBeInTheDocument()
  })

  it('says it is an AI question, when it was checked, and what was asked', () => {
    render(<InsightCard result={{ ...RESULT, computed_at: new Date(Date.now() - 130_000).toISOString() }} binding={BINDING} />)
    expect(screen.getByText('AI question · checked 2 min ago')).toBeInTheDocument()
    expect(screen.getByText('How is picking going?')).toBeInTheDocument()
  })

  it('shows all the evidence, or opens a chat', () => {
    const onEvidence = vi.fn(); const onOpenChat = vi.fn()
    render(<InsightCard result={RESULT} binding={BINDING} onEvidence={onEvidence} onOpenChat={onOpenChat} />)
    fireEvent.click(screen.getByRole('button', { name: 'Show evidence' }))
    expect(onEvidence).toHaveBeenCalledWith('all')
    fireEvent.click(screen.getByRole('button', { name: 'Open in chat' }))
    expect(onOpenChat).toHaveBeenCalledOnce()
  })

  it('dims a figure that is not in the data and says so', () => {
    render(<InsightCard result={RESULT} binding={BINDING} />)
    const fig = screen.getByText('999')
    expect(fig.className).toContain('is-unverified')
    expect(fig.getAttribute('title')).toContain('Not found in the data')
    expect(screen.getByText('61%').className).not.toContain('is-unverified')
  })

  it('reads "No target" for an unknown status', () => {
    render(<InsightCard result={{ ...RESULT, status: 'unknown' }} binding={BINDING} />)
    expect(screen.getByText('No target')).toBeInTheDocument()
  })

  it('keeps the last answer, dimmed, while updating', () => {
    const { container } = render(<InsightCard result={RESULT} binding={BINDING} running />)
    expect(screen.getByText('Updating…')).toBeInTheDocument()
    expect(container.querySelector('.insight-content.is-updating')).not.toBeNull()
    expect(screen.getByText('Facility 2 is behind plan.')).toBeInTheDocument()
  })

  it('shows the planning trace before the first answer', () => {
    render(<InsightCard result={null} binding={{ ...BINDING, plan_status: 'none' }} running
      steps={[{ id: 't1', label: 'Checked the existing metrics', status: 'done' }]} />)
    expect(screen.getByTestId('insight-planning')).toBeInTheDocument()
    expect(screen.getByText('Checked the existing metrics')).toBeInTheDocument()
  })

  it('offers to plan a question that has no plan', () => {
    const onPlan = vi.fn()
    render(<InsightCard result={null} binding={{ ...BINDING, plan_status: 'none' }} onPlan={onPlan} />)
    fireEvent.click(screen.getByText('Plan an answer'))
    expect(onPlan).toHaveBeenCalled()
  })

  it('keeps the last answer when the plan failed, with the error and Re-plan', () => {
    const onReplan = vi.fn()
    render(<InsightCard result={RESULT} binding={{ ...BINDING, plan_status: 'failed' }}
      error="Step s1: Unknown table 'ct_master.x'" onReplan={onReplan} />)
    expect(screen.getByText('Facility 2 is behind plan.')).toBeInTheDocument()
    expect(screen.getByText(/Unknown table/)).toBeInTheDocument()
    fireEvent.click(screen.getByText('Re-plan'))
    expect(onReplan).toHaveBeenCalled()
  })

  it('opens the evidence for a finding', () => {
    const onEvidence = vi.fn()
    render(<InsightCard result={RESULT} binding={BINDING} onEvidence={onEvidence} />)
    fireEvent.click(screen.getByText('Facility 1 is on plan.'))
    expect(onEvidence).toHaveBeenCalledWith(1)
  })
})

describe('StepTable', () => {
  it('highlights the rows a finding cites', () => {
    const { container } = render(<StepTable rows={[1]} step={{
      id: 's1', kind: 'sql', purpose: 'Picked vs plan', columns: ['facility', 'pct'], row_count: 2, ms: 9,
      rows: [{ facility: '1', pct: '98' }, { facility: '2', pct: '61' }], sql: 'SELECT 1',
    }} />)
    const cited = container.querySelectorAll('tr.is-cited')
    expect(cited).toHaveLength(1)
    expect(cited[0].textContent).toContain('61')
  })
})
