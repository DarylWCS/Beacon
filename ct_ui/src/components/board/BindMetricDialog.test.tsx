import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { BindMetricDialog } from './BindMetricDialog'
import type { Card } from '../../types/card'
import type { MetricSummary } from '../../api/metrics'
import type { AccumulatorSummary } from '../../api/accumulators'

const card = { id: 'c1', key: 'k', type: 'kpi', title: 'Old title', span: 1, position: 0, data: {} } as Card
const metrics: MetricSummary[] = [{ id: 'picks_hr', display_name: 'Picks / hr', unit: '/hr', formula: 'a/b' }]
const accs: AccumulatorSummary[] = [{ id: 'a', display_name: 'A', type: 'SUM', event_sources: [] }, { id: 'b', display_name: 'B', type: 'SUM', event_sources: [] }]

function setup(props = {}) {
  const onSubmit = vi.fn()
  const onCreateMetric = vi.fn()
  render(<BindMetricDialog card={card} metrics={metrics} accumulators={accs} eventTypeFields={{}}
    onSubmit={onSubmit} onCreateMetric={onCreateMetric} onClose={() => {}} {...props} />)
  return { onSubmit, onCreateMetric }
}

describe('BindMetricDialog', () => {
  it('lists existing metrics and autofills the title on select', () => {
    setup()
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks_hr' } })
    expect((screen.getByLabelText('Title') as HTMLInputElement).value).toBe('Picks / hr')
  })

  it('submits the binding payload', () => {
    const { onSubmit } = setup()
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks_hr' } })
    fireEvent.change(screen.getByLabelText('Window'), { target: { value: '7d' } })
    fireEvent.click(screen.getByRole('button', { name: /connect/i }))
    expect(onSubmit).toHaveBeenCalledWith({
      title: 'Picks / hr',
      binding: { metric_id: 'picks_hr', window: '7d', bucket: '1d', good: 'up' },
    })
  })

  it('blocks an invalid custom window', () => {
    setup()
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks_hr' } })
    fireEvent.change(screen.getByLabelText('Window'), { target: { value: 'custom' } })
    fireEvent.change(screen.getByLabelText('Custom window'), { target: { value: '24h' } })
    fireEvent.change(screen.getByLabelText('Custom bucket'), { target: { value: '5h' } })
    expect(screen.getByRole('button', { name: /connect/i })).toBeDisabled()
  })

  it('pre-fills from an existing binding (preset matched)', () => {
    const bound = { ...card, metric_binding: { metric_id: 'picks_hr', window: '7d', bucket: '1d', good: 'down' } } as Card
    const onSubmit = vi.fn()
    render(<BindMetricDialog card={bound} metrics={metrics} accumulators={accs} eventTypeFields={{}}
      onSubmit={onSubmit} onCreateMetric={vi.fn()} onClose={() => {}} />)
    expect((screen.getByLabelText('Metric') as HTMLSelectElement).value).toBe('picks_hr')
    expect((screen.getByLabelText('Window') as HTMLSelectElement).value).toBe('7d')  // preset selected, not 'custom'
  })

  it('creates a metric inline and selects it', async () => {
    const created: MetricSummary = { id: 'new_m', display_name: 'New M', unit: '', formula: 'a' }
    const onCreateMetric = vi.fn().mockResolvedValue(created)
    setup({ onCreateMetric })
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: '__new__' } })
    fireEvent.change(screen.getByLabelText('New metric name'), { target: { value: 'New M' } })
    fireEvent.change(screen.getByLabelText('Formula'), { target: { value: 'a' } })
    fireEvent.click(screen.getByRole('button', { name: /create metric/i }))
    expect(onCreateMetric).toHaveBeenCalledWith({ id: 'new_m', display_name: 'New M', formula: 'a', unit: '' })
    await waitFor(() => expect((screen.getByLabelText('Metric') as HTMLSelectElement).value).toBe('new_m'))
  })

  it('shows the Group by picker for a bar card and includes it in the payload', () => {
    const onSubmit = vi.fn()
    const barCard = { ...card, type: 'bar' } as Card
    const etf = { 'Perform a Pick': ['Warehouse', 'Employee'] }
    const accsWithSrc = [{ id: 'picks_hr', display_name: 'Picks / hr', type: 'SUM', event_sources: [{ event_type: 'Perform a Pick', field: 'Pick Qty' }] }]
    const ms = [{ id: 'picks_hr', display_name: 'Picks / hr', unit: '/hr', formula: 'picks_hr' }]
    render(<BindMetricDialog card={barCard} metrics={ms} accumulators={accsWithSrc} eventTypeFields={etf}
      onSubmit={onSubmit} onCreateMetric={vi.fn()} onClose={() => {}} />)
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks_hr' } })
    fireEvent.change(screen.getByLabelText('Group by'), { target: { value: 'Warehouse' } })
    fireEvent.click(screen.getByRole('button', { name: /connect/i }))
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({
      binding: expect.objectContaining({ group_by: 'Warehouse' }),
    }))
  })

  it('hides the Group by picker for a kpi card', () => {
    render(<BindMetricDialog card={card} metrics={metrics} accumulators={accs} eventTypeFields={{}}
      onSubmit={vi.fn()} onCreateMetric={vi.fn()} onClose={() => {}} />)
    expect(screen.queryByLabelText('Group by')).toBeNull()
  })
})
