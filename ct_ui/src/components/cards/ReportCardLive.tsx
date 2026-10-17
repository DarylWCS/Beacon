import { useCallback, useMemo, useRef, useState } from 'react'
import { ParamInput } from '../reports/ParamInput'
import { Button } from '../ui/Button'
import { Icon } from '../ui/Icon'
import { useReportRun, useReports } from '../../hooks/useReports'
import { exportReport, reportOptions } from '../../api/reports'
import { formatCell, initialValues, sparkTitle } from '../../lib/reportFormat'
import { Sparkline } from '../charts/Sparkline'
import { SparkBars } from '../charts/SparkBars'
import { BreachedFooter, RagCell } from './TableCard'
import { reportValuesWithBoard, useBoardScope, type BoardScope } from '../../lib/boardScope'
import { useToastStore } from '../../store/toast'
import type { ReportBinding } from '../../types/card'
import type { ParamValue, Report, ReportSort } from '../../types/report'

const center = { height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center',
  fontSize: 12.5, textAlign: 'center' as const, padding: '0 16px' }

/** A table card bound to a stored report. Viewers can change the criteria and the sort
 *  here; the card's saved criteria, then the board's variables, are where it starts (and
 *  what Reset returns to). */
export function ReportCardLive({ binding }: { binding: ReportBinding }) {
  const scope = useBoardScope()
  const reportsQ = useReports()
  const report = reportsQ.data?.find((r) => r.id === binding.report_id)
  if (reportsQ.isLoading) return <div data-testid="report-loading" style={{ ...center, color: 'var(--text-faint)' }}>Loading…</div>
  if (!report) {
    return <div data-testid="report-missing" style={{ ...center, color: 'var(--neg)' }}>
      {reportsQ.isError ? 'Reports are unavailable' : 'This report no longer exists. Connect the card to another one.'}
    </div>
  }
  // A new board value starts the criteria again from the board.
  return <ReportView key={JSON.stringify(scope)} report={report} binding={binding} scope={scope} />
}

function ReportView({ report, binding, scope }: { report: Report; binding: ReportBinding; scope: BoardScope }) {
  const start = useMemo(() => initialValues(report.params, reportValuesWithBoard(report.params, binding.params, scope)),
    [report.params, binding.params, scope])
  const [values, setValues] = useState<Record<string, ParamValue>>(start)
  const [sort, setSort] = useState<ReportSort | null>(binding.sort ?? report.default_sort)
  // An exception table: breached-only to start, as the card says; the toggle is not saved.
  const ragColumn = binding.rag_column ?? null
  const [only, setOnly] = useState<'breached' | 'all'>(binding.only ?? 'all')
  const run = useReportRun(report.id, values, sort, scope.asOf, ragColumn ? { rag_column: ragColumn, only } : null)
  const push = useToastStore((s) => s.push)
  const [exporting, setExporting] = useState(false)

  // Options only depend on placeholder criteria; a ref keeps the loader stable so a
  // select does not refetch its choices every time another criterion changes.
  const valuesRef = useRef(values)
  valuesRef.current = values
  const loadOptions = useCallback((name: string) => {
    const others = { ...valuesRef.current }
    delete others[name]
    return reportOptions(report.id, name, others, scope.asOf)
  }, [report.id, scope.asOf])

  const pages = run.data?.pages ?? []
  const columns = pages[0]?.columns ?? report.columns
  const rows = pages.flatMap((p) => p.rows)
  const seriesBuckets = pages[0]?.series_buckets ?? {}
  const seriesErrors = Object.entries(pages[0]?.series_errors ?? {})
  const changed = JSON.stringify(values) !== JSON.stringify(start)

  const setValue = (name: string, v: ParamValue) => setValues((prev) => {
    const next = { ...prev }
    if (v === null || v === '') delete next[name]
    else next[name] = v
    return next
  })
  const toggleSort = (k: string) => setSort((s) =>
    s?.column === k ? { column: k, dir: s.dir === 'asc' ? 'desc' : 'asc' } : { column: k, dir: 'asc' })

  async function doExport() {
    setExporting(true)
    try {
      const { blob, truncatedAt } = await exportReport(report.id, { params: values, sort, ...(scope.asOf ? { as_of: scope.asOf } : {}) })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `${report.id}.csv`
      a.click()
      URL.revokeObjectURL(url)
      if (truncatedAt) push(`Export stopped at ${truncatedAt.toLocaleString()} rows`, 'neutral')
    } catch (e) {
      push(e instanceof Error ? e.message : 'Export failed', 'neutral')
    } finally {
      setExporting(false)
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10, minHeight: 0, height: '100%' }}>
      {report.params.length > 0 && (
        <div role="group" aria-label="Report criteria" style={{ display: 'flex', flexWrap: 'wrap', gap: 6, alignItems: 'center' }}>
          {report.params.map((p) => (
            <ParamInput key={p.name} param={p} value={values[p.name]} loadOptions={loadOptions}
              onChange={(v) => setValue(p.name, v)} />
          ))}
          {changed && <Button size="sm" variant="outline" onClick={() => setValues(start)}>Reset</Button>}
        </div>
      )}

      <div className="scroll" style={{ flex: 1, minHeight: 120, maxHeight: 460, overflow: 'auto', margin: '0 -4px' }}>
        {run.isError ? (
          <div data-testid="report-error" style={{ ...center, color: 'var(--neg)' }}>{(run.error as Error)?.message ?? 'Unavailable'}</div>
        ) : run.isLoading ? (
          <div data-testid="report-loading" style={{ ...center, color: 'var(--text-faint)' }}>Loading…</div>
        ) : rows.length === 0 ? (
          <div data-testid="report-empty" style={{ ...center, color: 'var(--text-faint)' }}>No rows match these criteria.</div>
        ) : (
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12.5 }}>
            <thead>
              <tr>
                {columns.map((c) => {
                  const on = sort?.column === c.k
                  if (c.format === 'spark') {
                    return (
                      <th key={c.k} aria-sort="none" className="eyebrow"
                        style={{ position: 'sticky', top: 0, background: 'var(--surface)', textAlign: 'left',
                          padding: '0 10px 8px', borderBottom: '1px solid var(--border)', whiteSpace: 'nowrap',
                          fontSize: 10.5, color: 'var(--text-faint)', fontWeight: 'var(--label-weight)' as never }}>
                        {c.label}
                      </th>
                    )
                  }
                  return (
                    <th key={c.k} aria-sort={on ? (sort!.dir === 'asc' ? 'ascending' : 'descending') : 'none'}
                      style={{ position: 'sticky', top: 0, background: 'var(--surface)', textAlign: c.align,
                        padding: '0 10px 8px', borderBottom: '1px solid var(--border)', whiteSpace: 'nowrap' }}>
                      <button type="button" onClick={() => toggleSort(c.k)} className="eyebrow"
                        style={{ border: 'none', background: 'transparent', padding: 0, cursor: 'pointer', font: 'inherit',
                          fontSize: 10.5, color: on ? 'var(--text)' : 'var(--text-faint)', fontWeight: 'var(--label-weight)' as never }}>
                        {c.label}{on ? (sort!.dir === 'asc' ? ' ↑' : ' ↓') : ''}
                      </button>
                    </th>
                  )
                })}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, ri) => (
                <tr key={ri} className="tr-hover" style={{ borderBottom: '1px solid var(--gray-100)' }}>
                  {columns.map((c, ci) => (
                    <td key={c.k} style={{ textAlign: c.align, padding: '7px 10px', whiteSpace: 'nowrap',
                      fontVariantNumeric: c.align === 'right' ? 'tabular-nums' : undefined }}>
                      {c.format === 'spark'
                        ? <SparkCell values={r[ci]} starts={seriesBuckets[c.k]} style={c.spark_style ?? 'line'} />
                        : c.k === ragColumn ? <RagCell value={r[ci]} /> : formatCell(r[ci], c.format)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {ragColumn && run.isSuccess && (
        <BreachedFooter shown={rows.length} hidden={pages[0]?.hidden_count} only={only} onToggle={setOnly} />
      )}

      {seriesErrors.length > 0 && (
        <div data-testid="series-errors" style={{ fontSize: 11.5, color: 'var(--warn)' }}>
          {seriesErrors.map(([k, msg]) => (
            <div key={k}>{columns.find((c) => c.k === k)?.label ?? k}: unavailable — {msg}</div>
          ))}
        </div>
      )}

      <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 11.5, color: 'var(--text-faint)' }}>
        <span data-testid="report-count" style={{ flex: 1 }}>
          {run.isSuccess && `${rows.length.toLocaleString()} row${rows.length === 1 ? '' : 's'}${run.hasNextPage ? ' · more available' : ''}`}
        </span>
        {run.hasNextPage && (
          <Button size="sm" variant="outline" disabled={run.isFetchingNextPage} onClick={() => run.fetchNextPage()}>
            {run.isFetchingNextPage ? 'Loading…' : 'Load more'}
          </Button>
        )}
        <Button size="sm" variant="outline" disabled={exporting || !run.isSuccess} onClick={doExport}>
          <Icon name="download" size={13} />{exporting ? 'Exporting…' : 'CSV'}
        </Button>
      </div>
    </div>
  )
}

/** A row's series as a small sparkline; nothing for a row with no key or a failed query. */
function SparkCell({ values, starts, style }: { values: unknown; starts?: string[]; style: 'line' | 'bar' }) {
  if (!Array.isArray(values) || values.length < 2) return null
  const points = values.map((v) => (typeof v === 'number' ? v : 0))
  return (
    <span data-testid="spark-cell" title={sparkTitle(points, starts)} style={{ display: 'inline-block', verticalAlign: 'middle' }}>
      {style === 'bar'
        // A series column's last point is the period in progress (dated buckets); lighter.
        ? <SparkBars values={points} w={72} h={20} lastPartial={!!starts} />
        : <Sparkline values={points} w={72} h={20} fill={false} strokeW={1.5} />}
    </span>
  )
}
