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
      type: 'kpi',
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

  it('blocks connect for a bar card with no groupable fields', () => {
    const barCard = { ...card, type: 'bar' } as Card
    const ms = [{ id: 'picks_hr', display_name: 'Picks / hr', unit: '/hr', formula: 'picks_hr' }]
    const accsWithSrc = [{ id: 'picks_hr', display_name: 'P', type: 'SUM', event_sources: [{ event_type: 'Perform a Pick', field: 'Pick Qty' }] }]
    render(<BindMetricDialog card={barCard} metrics={ms} accumulators={accsWithSrc} eventTypeFields={{}}
      onSubmit={vi.fn()} onCreateMetric={vi.fn()} onClose={() => {}} />)
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks_hr' } })
    expect(screen.getByText(/no groupable fields/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /connect/i })).toBeDisabled()
  })

  it('renders the Chart type selector seeded from card.type', () => {
    const barCard = { ...card, type: 'bar' } as Card
    const ms = [{ id: 'picks_hr', display_name: 'Picks / hr', unit: '/hr', formula: 'picks_hr' }]
    const accsWithSrc = [{ id: 'picks_hr', display_name: 'P', type: 'SUM', event_sources: [{ event_type: 'Perform a Pick', field: 'Pick Qty' }] }]
    render(<BindMetricDialog card={barCard} metrics={ms} accumulators={accsWithSrc} eventTypeFields={{ 'Perform a Pick': ['Warehouse'] }}
      onSubmit={vi.fn()} onCreateMetric={vi.fn()} onClose={() => {}} />)
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks_hr' } })
    expect((screen.getByLabelText('Chart type') as HTMLSelectElement).value).toBe('bar')
    expect(screen.getByLabelText('Group by')).toBeInTheDocument()
  })

  it('switching chart type to bar reveals Group by and includes type in payload', () => {
    const onSubmit = vi.fn()
    const ms = [{ id: 'picks_hr', display_name: 'Picks / hr', unit: '/hr', formula: 'picks_hr' }]
    const accsWithSrc = [{ id: 'picks_hr', display_name: 'P', type: 'SUM', event_sources: [{ event_type: 'Perform a Pick', field: 'Pick Qty' }] }]
    render(<BindMetricDialog card={card} metrics={ms} accumulators={accsWithSrc} eventTypeFields={{ 'Perform a Pick': ['Warehouse'] }}
      onSubmit={onSubmit} onCreateMetric={vi.fn()} onClose={() => {}} />)
    // kpi card: no Group by initially
    expect(screen.queryByLabelText('Group by')).toBeNull()
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks_hr' } })
    fireEvent.change(screen.getByLabelText('Chart type'), { target: { value: 'bar' } })
    expect(screen.getByLabelText('Group by')).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Group by'), { target: { value: 'Warehouse' } })
    fireEvent.click(screen.getByRole('button', { name: /connect/i }))
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({
      type: 'bar',
      binding: expect.objectContaining({ group_by: 'Warehouse' }),
    }))
  })

  it('clears the group dimension when chart type changes', () => {
    const ms = [{ id: 'picks_hr', display_name: 'Picks / hr', unit: '/hr', formula: 'picks_hr' }]
    const accsWithSrc = [{ id: 'picks_hr', display_name: 'P', type: 'SUM', event_sources: [{ event_type: 'Perform a Pick', field: 'Pick Qty' }] }]
    const etf = { 'Perform a Pick': ['Warehouse'] }
    render(<BindMetricDialog card={{ ...card, type: 'bar' } as Card} metrics={ms} accumulators={accsWithSrc} eventTypeFields={etf}
      onSubmit={vi.fn()} onCreateMetric={vi.fn()} onClose={() => {}} />)
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks_hr' } })
    fireEvent.change(screen.getByLabelText('Group by'), { target: { value: 'Warehouse' } })
    // donut is no longer offered for a bar card; bullet takes an optional grouping
    expect(screen.queryByRole('option', { name: 'Donut' })).toBeNull()
    fireEvent.change(screen.getByLabelText('Chart type'), { target: { value: 'bullet' } })
    expect((screen.getByLabelText('Group by') as HTMLSelectElement).value).toBe('')
  })

  it('switching metric clears a stale group dimension', () => {
    const barCard = { ...card, type: 'bar' } as Card
    const ms = [
      { id: 'picks_hr', display_name: 'Picks / hr', unit: '/hr', formula: 'picks_hr' },
      { id: 'units_hr', display_name: 'Units / hr', unit: '/hr', formula: 'units_hr' },
    ]
    const accsWithSrc: AccumulatorSummary[] = [
      { id: 'picks_hr', display_name: 'Picks', type: 'SUM', event_sources: [{ event_type: 'Pick', field: 'Qty' }] },
      { id: 'units_hr', display_name: 'Units', type: 'SUM', event_sources: [{ event_type: 'Move', field: 'Qty' }] },
    ]
    const etf = { Pick: ['Warehouse', 'Employee'], Move: ['Zone'] }
    render(<BindMetricDialog card={barCard} metrics={ms} accumulators={accsWithSrc} eventTypeFields={etf}
      onSubmit={vi.fn()} onCreateMetric={vi.fn()} onClose={() => {}} />)
    // Select metric A and pick a dimension
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks_hr' } })
    fireEvent.change(screen.getByLabelText('Group by'), { target: { value: 'Warehouse' } })
    expect((screen.getByLabelText('Group by') as HTMLSelectElement).value).toBe('Warehouse')
    // Switch to metric B — dimension should be cleared
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'units_hr' } })
    expect((screen.getByLabelText('Group by') as HTMLSelectElement).value).toBe('')
    // Connect must be disabled until a new dimension is chosen
    expect(screen.getByRole('button', { name: /connect/i })).toBeDisabled()
  })

  it('offers the breakdowns the API lists and hides buckets finer than the metric', () => {
    const daily: MetricSummary[] = [{ id: 'fill', display_name: 'Fill', unit: '%', formula: 'a/b',
      breakdowns: ['company_code', 'warehouse_code'], detail_level: '1d' }]
    const bar = { ...card, type: 'bar' } as Card
    render(<BindMetricDialog card={bar} metrics={daily} accumulators={accs} eventTypeFields={{}}
      onSubmit={vi.fn()} onCreateMetric={vi.fn()} onClose={() => {}} />)
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'fill' } })
    const groups = Array.from((screen.getByLabelText('Group by') as HTMLSelectElement).options).map((o) => o.value)
    expect(groups).toEqual(['', 'company_code', 'warehouse_code'])
    const windows = Array.from((screen.getByLabelText('Window') as HTMLSelectElement).options).map((o) => o.value)
    expect(windows).not.toContain('24h')
    expect(windows).toContain('30d')
    expect(windows).toContain('12M')
    expect(screen.getByText(/This metric is daily/)).toBeTruthy()
  })

  describe('splitting and filters', () => {
    const split: MetricSummary[] = [{ id: 'ps', display_name: 'Picks (shippers)', unit: '', formula: 'p',
      breakdowns: ['employee', 'section', 'warehouse'] }]
    const lineCard = { ...card, type: 'line' } as Card

    it('lets a line card split into one line per group, or not', () => {
      const { onSubmit } = setup({ card: lineCard, metrics: split })
      fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'ps' } })
      expect(screen.getByRole('button', { name: /connect/i })).toBeEnabled()   // a single line is fine
      fireEvent.change(screen.getByLabelText('Group by'), { target: { value: 'warehouse' } })
      fireEvent.click(screen.getByRole('button', { name: /connect/i }))
      expect(onSubmit.mock.calls[0][0].binding.group_by).toBe('warehouse')
    })

    it('adds filters to the binding and suggests values', async () => {
      const load = vi.fn().mockResolvedValue(['01', '02'])
      const { onSubmit } = setup({ card: lineCard, metrics: split, loadDimensionValues: load })
      fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'ps' } })
      fireEvent.click(screen.getByRole('button', { name: /add filter/i }))
      fireEvent.change(screen.getByLabelText('Filter 1 dimension'), { target: { value: 'warehouse' } })
      await waitFor(() => expect(load).toHaveBeenCalledWith('ps', 'warehouse'))
      await waitFor(() => expect(document.querySelectorAll('#bm-filter-values-0 option')).toHaveLength(2))
      expect(screen.getByRole('button', { name: /connect/i })).toBeDisabled()  // no value yet
      fireEvent.change(screen.getByLabelText('Filter 1 value'), { target: { value: '01' } })
      fireEvent.click(screen.getByRole('button', { name: /add filter/i }))
      fireEvent.change(screen.getByLabelText('Filter 2 dimension'), { target: { value: 'section' } })
      fireEvent.change(screen.getByLabelText('Filter 2 value'), { target: { value: '03' } })
      // a filtered dimension is no longer offered to split by
      const groupOpts = Array.from((screen.getByLabelText('Group by') as HTMLSelectElement).options).map((o) => o.value)
      expect(groupOpts).toEqual(['', 'employee'])
      fireEvent.click(screen.getByRole('button', { name: /connect/i }))
      expect(onSubmit.mock.calls[0][0].binding.filters).toEqual({ warehouse: '01', section: '03' })
    })

    it('pre-fills filters from an existing binding and can remove one', () => {
      const bound = { ...lineCard, metric_binding: { metric_id: 'ps', window: '24h', bucket: '1h',
        filters: { warehouse: '01' } } } as Card
      const { onSubmit } = setup({ card: bound, metrics: split })
      expect((screen.getByLabelText('Filter 1 value') as HTMLInputElement).value).toBe('01')
      fireEvent.click(screen.getByRole('button', { name: 'Remove filter 1' }))
      fireEvent.click(screen.getByRole('button', { name: /connect/i }))
      expect(onSubmit.mock.calls[0][0].binding.filters).toBeUndefined()
    })
  })
})

describe('BindMetricDialog and the board', () => {
  it('follows the board unless told not to', () => {
    const { onSubmit } = setup()
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks_hr' } })
    expect(screen.getByLabelText("Follow the board's variables")).toBeChecked()
    fireEvent.click(screen.getByLabelText("Follow the board's variables"))
    fireEvent.click(screen.getByRole('button', { name: /connect/i }))
    expect(onSubmit.mock.calls[0][0].binding.ignore_board).toBe(true)
  })

  it('warns that a KPI on a metric without thresholds is not coloured', () => {
    setup({ metrics: [{ ...metrics[0], thresholds: null }] })
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks_hr' } })
    expect(screen.getByRole('note')).toHaveTextContent(/no red \/ amber \/ green thresholds/)
  })

  it('does not warn when the metric has thresholds', () => {
    setup({ metrics: [{ ...metrics[0], thresholds: { red: '< 95', amber: '< 98', green: '>= 98' } }] })
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks_hr' } })
    expect(screen.queryByRole('note')).toBeNull()
  })
})

describe('BindMetricDialog targets and bars', () => {
  const ms: MetricSummary[] = [
    { id: 'picks', display_name: 'Picks', unit: '', formula: 'a', detail_level: '1h', thresholds: null },
    { id: 'budget', display_name: 'Budget picks', unit: '', formula: 'b', detail_level: '1d' },
  ]

  it('saves a target metric on the binding', () => {
    const { onSubmit } = setup({ metrics: ms })
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks' } })
    fireEvent.change(screen.getByLabelText('Window'), { target: { value: '7d' } })
    fireEvent.change(screen.getByLabelText('Target'), { target: { value: 'metric' } })
    expect(screen.getByRole('button', { name: /connect/i })).toBeDisabled()
    fireEvent.change(screen.getByLabelText('Target metric'), { target: { value: 'budget' } })
    fireEvent.click(screen.getByRole('button', { name: /connect/i }))
    expect(onSubmit.mock.calls[0][0].binding.target).toEqual({ kind: 'metric', metric_id: 'budget' })
  })

  it('warns when the target is too coarse for the bucket', () => {
    setup({ metrics: ms })
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks' } })
    fireEvent.change(screen.getByLabelText('Window'), { target: { value: '12h' } })
    fireEvent.change(screen.getByLabelText('Target'), { target: { value: 'metric' } })
    fireEvent.change(screen.getByLabelText('Target metric'), { target: { value: 'budget' } })
    expect(screen.getAllByRole('note').some((n) => /daily/.test(n.textContent ?? ''))).toBe(true)
  })

  it('offers the green threshold only when the metric has one, and a fixed value', () => {
    const { onSubmit } = setup({ metrics: ms })
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks' } })
    expect((screen.getByRole('option', { name: /green threshold/i }) as HTMLOptionElement).disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('Target'), { target: { value: 'value' } })
    fireEvent.change(screen.getByLabelText('Target value'), { target: { value: '95' } })
    fireEvent.click(screen.getByRole('button', { name: /connect/i }))
    expect(onSubmit.mock.calls[0][0].binding.target).toEqual({ kind: 'value', value: 95 })
  })

  it('saves a bar across and sorted largest first unless changed', () => {
    const { onSubmit } = setup({ card: { ...card, type: 'bar' } as Card, metrics: [{ ...ms[0], breakdowns: ['warehouse'] }] })
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks' } })
    fireEvent.change(screen.getByLabelText('Group by'), { target: { value: 'warehouse' } })
    fireEvent.click(screen.getByRole('button', { name: /connect/i }))
    expect(onSubmit.mock.calls[0][0].binding).toMatchObject({ horizontal: true, sort: 'desc' })
  })

  it('offers donut only when the card already is one', () => {
    setup()
    expect(screen.queryByRole('option', { name: 'Donut' })).toBeNull()
    expect(screen.getByRole('option', { name: /bullet/i })).toBeInTheDocument()
  })
})


describe('BindMetricDialog last year', () => {
  it('a line can compare with last year; other types do not offer it', () => {
    const { onSubmit } = setup({ card: { ...card, type: 'line' } as Card })
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks_hr' } })
    fireEvent.click(screen.getByLabelText('Compare with last year'))
    fireEvent.click(screen.getByRole('button', { name: /connect/i }))
    expect(onSubmit.mock.calls[0][0].binding.compare_last_year).toBe(true)
    fireEvent.change(screen.getByLabelText('Chart type'), { target: { value: 'kpi' } })
    expect(screen.queryByLabelText('Compare with last year')).toBeNull()
  })
})

describe('BindMetricDialog heatmap and stacked bar', () => {
  const ms: MetricSummary[] = [{ id: 'picks', display_name: 'Picks', unit: '', formula: 'a', detail_level: '1h', breakdowns: ['warehouse'] }]

  it('a heatmap is hourly over whole days and cannot be grouped', () => {
    const { onSubmit } = setup({ metrics: ms })
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks' } })
    fireEvent.change(screen.getByLabelText('Chart type'), { target: { value: 'heatmap' } })
    expect(screen.getByLabelText('Group by')).toBeDisabled()
    const windows = [...(screen.getByLabelText('Window') as HTMLSelectElement).options].map((o) => o.value)
    expect(windows).toEqual(['7d', '14d'])
    fireEvent.click(screen.getByRole('button', { name: /connect/i }))
    expect(onSubmit.mock.calls[0][0]).toMatchObject({ type: 'heatmap', binding: { window: '7d', bucket: '1h' } })
    expect(onSubmit.mock.calls[0][0].binding.group_by).toBeUndefined()
  })

  it('a stacked bar needs a grouping and stands up by default', () => {
    const { onSubmit } = setup({ metrics: ms })
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks' } })
    fireEvent.change(screen.getByLabelText('Chart type'), { target: { value: 'stacked_bar' } })
    expect(screen.getByRole('button', { name: /connect/i })).toBeDisabled()
    fireEvent.change(screen.getByLabelText('Group by'), { target: { value: 'warehouse' } })
    fireEvent.click(screen.getByRole('button', { name: /connect/i }))
    const b = onSubmit.mock.calls[0][0].binding
    expect(b.group_by).toBe('warehouse')
    expect(b.horizontal).toBeUndefined()
    expect(screen.queryByLabelText('Target')).toBeNull()
  })
})

describe('BindMetricDialog progress style', () => {
  it('needs a target, then saves the value variant', () => {
    const { onSubmit } = setup({ metrics: [...metrics, { id: 'plan_m', display_name: 'Plan', unit: '', formula: 'a' }] })
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks_hr' } })
    fireEvent.change(screen.getByLabelText('Style'), { target: { value: 'value' } })
    expect(screen.getByRole('button', { name: /connect/i })).toBeDisabled()
    fireEvent.change(screen.getByLabelText('Target'), { target: { value: 'value' } })
    fireEvent.change(screen.getByLabelText('Target value'), { target: { value: '1500' } })
    fireEvent.change(screen.getByLabelText('Show as'), { target: { value: 'value' } })
    fireEvent.click(screen.getByRole('button', { name: /connect/i }))
    expect(onSubmit.mock.calls[0][0].binding).toMatchObject({ variant: 'value', show: 'value',
      target: { kind: 'value', value: 1500 } })
  })
})
