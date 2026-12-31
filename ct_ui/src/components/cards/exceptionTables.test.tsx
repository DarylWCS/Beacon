import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { TableCard } from './TableCard'
import { ReportCardLive } from './ReportCardLive'
import { QueryCardLive } from './QueryCardLive'
import * as reportsApi from '../../api/reports'
import { apiClient } from '../../lib/api'
import { metricValueToHeatmap, metricValueToStackedBar } from '../../lib/metricCard'
import type { Report, ReportRun } from '../../types/report'
import type { TableData } from '../../types/card'

function withClient(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>)
}

beforeEach(() => vi.restoreAllMocks())

describe('heatmap and stacked mappings', () => {
  it('pivots hours x days, drops hours with no data on any day, keeps gaps null', () => {
    const labels = ['2026-10-12T06:00:00', '2026-10-12T07:00:00', '2026-10-12T08:00:00',
      '2026-10-13T06:00:00', '2026-10-13T07:00:00', '2026-10-13T08:00:00']
    const hm = metricValueToHeatmap({ metric: 'p', display_name: 'P', unit: 'picks', bucket_labels: labels,
      spark: [4, 0, 0, 0, 9, 0], has_data: [true, false, false, true, true, false] })
    expect(hm.rows).toEqual(['06:00', '07:00'])                  // 08:00 had nothing either day
    expect(hm.cols).toEqual(['Mon 12', 'Tue 13'])
    expect(hm.values).toEqual([[4, 0], [null, 9]])               // a real zero is 0, a gap null
  })

  it('stacked: one segment per series, Other kept', () => {
    const s = metricValueToStackedBar({ metric: 'p', display_name: 'P', unit: 'u', bucket_labels: ['2026-10-12T00:00:00'],
      series: [{ name: '01', values: [3] }, { name: 'Other', values: [1], other: true }] }, false, '1d')
    expect(s.series.map((x) => [x.name, !!x.other])).toEqual([['01', false], ['Other', true]])
  })
})

describe('exception table', () => {
  const data: TableData = {
    cols: [{ k: 'id', label: 'Id' }, { k: 'status', label: 'Status', type: 'rag' }],
    rows: [{ id: '3', status: 'red' }, { id: '2', status: 'amber' }], only: 'breached', hiddenCount: 188,
  }

  it('draws the RAG column as a pill and counts what is hidden', () => {
    const onToggle = vi.fn()
    const { container } = render(<TableCard data={data} onToggleOnly={onToggle} />)
    expect(container.querySelector('[data-rag="red"]')).toHaveTextContent('red')
    expect(screen.getByTestId('breached-footer')).toHaveTextContent('2 breached · 188 OK hidden')
    fireEvent.click(screen.getByRole('button', { name: 'Show all' }))
    expect(onToggle).toHaveBeenCalledWith('all')
  })

  it('a query card toggles to every row by re-querying, without saving the card', async () => {
    const get = vi.spyOn(apiClient, 'get').mockImplementation(async (path: string) =>
      (path.includes('only=all') ? { ...data, only: 'all', hiddenCount: undefined, rows: [...data.rows, { id: '1', status: 'green' }] } : data) as never)
    const patch = vi.spyOn(apiClient, 'patch')
    withClient(<QueryCardLive cardId="q1" type="table" binding={{ sql: 'SELECT 1', shape: { rag: 'status' }, only: 'breached' }} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Show all' }))
    await waitFor(() => expect(screen.getByTestId('breached-footer')).toHaveTextContent('3 rows, breaches first'))
    expect(get.mock.calls.some(([p]) => String(p).includes('only=all'))).toBe(true)
    expect(patch).not.toHaveBeenCalled()
  })

  it('a report card runs breached-only with its RAG column and shows the hidden count', async () => {
    const report: Report = { id: 'late', name: 'Late', description: '', category: 'Ops', visibility: 'shared', owner: null,
      row_limit: 50, default_sort: null, params: [],
      columns: [{ k: 'id', label: 'Id', format: 'integer', align: 'right' }, { k: 'status', label: 'Status', format: 'text', align: 'left' }] }
    const run: ReportRun = { columns: report.columns, rows: [[3, 'red']], offset: 0, limit: 50, has_more: false,
      elapsed_ms: 2, applied: {}, hidden_count: 188 }
    vi.spyOn(reportsApi, 'listReports').mockResolvedValue([report])
    const runSpy = vi.spyOn(reportsApi, 'runReport').mockResolvedValue(run)
    const { container } = withClient(<ReportCardLive binding={{ report_id: 'late', params: {}, rag_column: 'status', only: 'breached' }} />)
    expect(await screen.findByTestId('breached-footer')).toHaveTextContent('1 breached · 188 OK hidden')
    expect(container.querySelector('[data-rag="red"]')).toBeInTheDocument()
    expect(runSpy.mock.calls[0][1]).toMatchObject({ rag_column: 'status', only: 'breached' })
    fireEvent.click(screen.getByRole('button', { name: 'Show all' }))
    await waitFor(() => expect(runSpy.mock.calls.some(([, b]) => b.only === 'all')).toBe(true))
  })
})
