import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { ConnectReportDialog } from './ConnectReportDialog'
import type { Card } from '../../types/card'
import type { Report } from '../../types/report'

const card = { id: 'c1', key: 'k', type: 'kpi', title: 'Old', span: 1, position: 0, data: {} } as Card

const base = { description: '', columns: [], default_sort: null, row_limit: 500, owner: null }
const REPORTS: Report[] = [
  { ...base, id: 'by_emp', name: 'Shippers by employee', category: 'Productivity', visibility: 'system',
    params: [{ name: 'period', label: 'Completed', type: 'date_range', required: true, default: 'last_7_days',
               column: null, options: null, options_sql: null, help: null },
             { name: 'warehouse', label: 'Warehouse', type: 'select', required: false, default: null,
               column: 'warehouse', options: ['01', '02'], options_sql: null, help: null }] },
  { ...base, id: 'mine', name: 'My list', category: 'Outbound', visibility: 'private', params: [] },
]

function setup(props = {}) {
  const onSubmit = vi.fn()
  render(<ConnectReportDialog card={card} reports={REPORTS} onSubmit={onSubmit} onClose={() => {}} {...props} />)
  return { onSubmit }
}

describe('ConnectReportDialog', () => {
  it('groups reports by category and fills the title and defaults on choose', () => {
    const { onSubmit } = setup()
    const groups = Array.from(document.querySelectorAll('optgroup')).map((g) => g.label)
    expect(groups).toEqual(['Outbound', 'Productivity'])
    expect(screen.getByRole('option', { name: 'My list · Mine' })).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Report'), { target: { value: 'by_emp' } })
    expect((screen.getByLabelText('Title') as HTMLInputElement).value).toBe('Shippers by employee')
    fireEvent.change(screen.getByLabelText('Warehouse'), { target: { value: '02' } })
    fireEvent.click(screen.getByRole('button', { name: 'Connect' }))
    expect(onSubmit).toHaveBeenCalledWith({
      title: 'Shippers by employee',
      binding: { report_id: 'by_emp', params: { period: 'last_7_days', warehouse: '02' }, sort: null },
    })
  })

  it('needs every required criterion', () => {
    setup()
    fireEvent.change(screen.getByLabelText('Report'), { target: { value: 'by_emp' } })
    fireEvent.change(screen.getByLabelText('Completed'), { target: { value: '__custom__' } })
    fireEvent.change(screen.getByLabelText('Completed from'), { target: { value: '2026-10-01' } })
    // only one end of the custom range: the default preset is still the value
    expect(screen.getByRole('button', { name: 'Connect' })).toBeEnabled()
    fireEvent.change(screen.getByLabelText('Completed to'), { target: { value: '2026-10-03' } })
    expect(screen.getByRole('button', { name: 'Connect' })).toBeEnabled()
  })

  it('pre-fills from an existing binding', () => {
    const bound = { ...card, type: 'table', title: 'WH2 by employee',
      report_binding: { report_id: 'by_emp', params: { period: 'yesterday', warehouse: '02' } } } as Card
    const { onSubmit } = setup({ card: bound })
    expect((screen.getByLabelText('Warehouse') as HTMLSelectElement).value).toBe('02')
    fireEvent.click(screen.getByRole('button', { name: 'Connect' }))
    expect(onSubmit.mock.calls[0][0]).toEqual({
      title: 'WH2 by employee',
      binding: { report_id: 'by_emp', params: { period: 'yesterday', warehouse: '02' }, sort: null },
    })
  })
})


describe('ConnectReportDialog exception tables', () => {
  const withCols: Report[] = [{ ...REPORTS[1], columns: [
    { k: 'id', label: 'Id', format: 'integer', align: 'right' },
    { k: 'status', label: 'Status', format: 'text', align: 'left' },
  ] }]

  it('saves the RAG column and breached-only; breached-only needs a column', () => {
    const { onSubmit } = setup({ reports: withCols })
    fireEvent.change(screen.getByLabelText('Report'), { target: { value: 'mine' } })
    expect(screen.getByLabelText('Breached rows only')).toBeDisabled()
    fireEvent.change(screen.getByLabelText('RAG column'), { target: { value: 'status' } })
    fireEvent.click(screen.getByLabelText('Breached rows only'))
    fireEvent.click(screen.getByRole('button', { name: /connect/i }))
    expect(onSubmit.mock.calls[0][0].binding).toMatchObject({ rag_column: 'status', only: 'breached' })
  })

  it('an ordinary table carries neither', () => {
    const { onSubmit } = setup({ reports: withCols })
    fireEvent.change(screen.getByLabelText('Report'), { target: { value: 'mine' } })
    fireEvent.click(screen.getByRole('button', { name: /connect/i }))
    expect(onSubmit.mock.calls[0][0].binding.rag_column).toBeUndefined()
  })
})
