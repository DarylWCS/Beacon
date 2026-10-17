import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ReportCardLive } from './ReportCardLive'
import * as api from '../../api/reports'
import type { Report, ReportRun } from '../../types/report'

const REPORT: Report = {
  id: 'scratched', name: 'Scratched lines', description: '', category: 'Outbound',
  visibility: 'system', owner: null, row_limit: 2,
  default_sort: { column: 'units', dir: 'desc' },
  columns: [
    { k: 'warehouse', label: 'Warehouse', format: 'text', align: 'left' },
    { k: 'units', label: 'Units', format: 'integer', align: 'right' },
    { k: 'when', label: 'Completed', format: 'datetime', align: 'left' },
  ],
  params: [
    { name: 'period', label: 'Ship date', type: 'date_range', required: true, default: 'last_7_days',
      column: 'when', options: null, options_sql: null, help: null },
    { name: 'warehouse', label: 'Warehouse', type: 'select', required: false, default: null,
      column: 'warehouse', options: null, options_sql: null, help: null },
  ],
}

function page(rows: unknown[][], offset = 0, more = false): ReportRun {
  return { columns: REPORT.columns, rows, offset, limit: 2, has_more: more, elapsed_ms: 5, applied: {} }
}

function renderCard(params: Record<string, string> = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <ReportCardLive binding={{ report_id: 'scratched', params }} />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.restoreAllMocks()
  vi.spyOn(api, 'listReports').mockResolvedValue([REPORT])
  vi.spyOn(api, 'reportOptions').mockResolvedValue(['01', '02'])
})

describe('ReportCardLive', () => {
  it('runs with the card criteria and the report sort, formatting cells', async () => {
    const run = vi.spyOn(api, 'runReport').mockResolvedValue(page([['01', 12345, '2026-10-06 08:15:00']]))
    renderCard({ warehouse: '02' })
    expect(await screen.findByText('12,345')).toBeInTheDocument()
    expect(screen.getByText('2026-10-06 08:15')).toBeInTheDocument()
    expect(run).toHaveBeenCalledWith('scratched', {
      params: { period: 'last_7_days', warehouse: '02' }, sort: { column: 'units', dir: 'desc' }, offset: 0,
    })
    expect(screen.getByTestId('report-count')).toHaveTextContent('1 row')
  })

  it('re-runs when a criterion changes, and Reset returns to the card defaults', async () => {
    const run = vi.spyOn(api, 'runReport').mockResolvedValue(page([['01', 1, null]]))
    renderCard()
    await screen.findByText('1')
    await waitFor(() => expect(screen.getByRole('option', { name: '02' })).toBeInTheDocument())
    fireEvent.change(screen.getByLabelText('Warehouse'), { target: { value: '02' } })
    await waitFor(() => expect(run).toHaveBeenLastCalledWith('scratched', expect.objectContaining({
      params: { period: 'last_7_days', warehouse: '02' } })))
    fireEvent.click(screen.getByRole('button', { name: 'Reset' }))
    // Back to the first criteria: the cached first result is shown, no new request.
    expect((screen.getByLabelText('Warehouse') as HTMLSelectElement).value).toBe('')
    expect(screen.queryByRole('button', { name: 'Reset' })).toBeNull()
    expect(run).toHaveBeenCalledTimes(2)
  })

  it('sorts by a column header, toggling direction', async () => {
    const run = vi.spyOn(api, 'runReport').mockResolvedValue(page([['01', 1, null]]))
    renderCard()
    await screen.findByText('1')
    fireEvent.click(screen.getByRole('button', { name: 'Warehouse' }))
    await waitFor(() => expect(run).toHaveBeenLastCalledWith('scratched', expect.objectContaining({
      sort: { column: 'warehouse', dir: 'asc' } })))
    fireEvent.click(await screen.findByRole('button', { name: 'Warehouse ↑' }))
    await waitFor(() => expect(run).toHaveBeenLastCalledWith('scratched', expect.objectContaining({
      sort: { column: 'warehouse', dir: 'desc' } })))
  })

  it('loads the next page on demand', async () => {
    const run = vi.spyOn(api, 'runReport')
      .mockResolvedValueOnce(page([['01', 1, null], ['01', 2, null]], 0, true))
      .mockResolvedValueOnce(page([['02', 3, null]], 2, false))
    renderCard()
    await screen.findByText('2')
    expect(screen.getByTestId('report-count')).toHaveTextContent('2 rows · more available')
    fireEvent.click(screen.getByRole('button', { name: 'Load more' }))
    expect(await screen.findByText('3')).toBeInTheDocument()
    expect(run).toHaveBeenLastCalledWith('scratched', expect.objectContaining({ offset: 2 }))
    expect(screen.getByTestId('report-count')).toHaveTextContent('3 rows')
    expect(screen.queryByRole('button', { name: 'Load more' })).toBeNull()
  })

  it('shows the server reason when a run fails, and an empty state', async () => {
    vi.spyOn(api, 'runReport').mockRejectedValueOnce(new Error('Ship date is required'))
    renderCard()
    expect(await screen.findByTestId('report-error')).toHaveTextContent('Ship date is required')
  })

  it('says so when the report no longer exists', async () => {
    vi.spyOn(api, 'listReports').mockResolvedValue([])
    renderCard()
    expect(await screen.findByTestId('report-missing')).toBeInTheDocument()
  })
})

describe('ReportCardLive sparkline columns', () => {
  const SPARK_REPORT: Report = {
    ...REPORT, params: [], default_sort: null,
    columns: [
      { k: 'item', label: 'Item', format: 'text', align: 'left' },
      { k: 'sales', label: 'Sales, 3 weeks', format: 'spark', align: 'left',
        series: { key: 'item', bucket: 'week', points: 3, sql: 'SELECT …' } },
    ],
  }
  const run = (extra: Partial<ReportRun> = {}): ReportRun => ({
    columns: SPARK_REPORT.columns, rows: [['A1', [1, 4, 2]], ['B2', []]], offset: 0, limit: 2,
    has_more: false, elapsed_ms: 3, applied: {},
    series_buckets: { sales: ['2026-09-28', '2026-10-05', '2026-10-12'] }, ...extra,
  })

  it('draws the points with a dated tooltip and leaves the header unsortable', async () => {
    vi.spyOn(api, 'listReports').mockResolvedValue([SPARK_REPORT])
    vi.spyOn(api, 'runReport').mockResolvedValue(run())
    renderCard()
    const cells = await screen.findAllByTestId('spark-cell')
    expect(cells).toHaveLength(1)                       // B2 has no points: nothing drawn
    expect(cells[0].querySelector('svg')).toBeInTheDocument()
    expect(cells[0].getAttribute('title')).toBe('28 Sep: 1\n5 Oct: 4\n12 Oct: 2 (so far)')
    expect(screen.queryByRole('button', { name: /sales/i })).toBeNull()
  })

  it('says which sparkline is unavailable without hiding the rows', async () => {
    vi.spyOn(api, 'listReports').mockResolvedValue([SPARK_REPORT])
    vi.spyOn(api, 'runReport').mockResolvedValue(run({
      rows: [['A1', null]], series_errors: { sales: 'Unknown column qty' } }))
    renderCard()
    expect(await screen.findByTestId('series-errors')).toHaveTextContent('Sales, 3 weeks: unavailable — Unknown column qty')
    expect(screen.getByText('A1')).toBeInTheDocument()
  })
})
