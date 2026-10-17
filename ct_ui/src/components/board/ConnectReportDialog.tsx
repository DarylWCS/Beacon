import { useMemo, useState } from 'react'
import { Modal } from '../ui/Modal'
import { Button } from '../ui/Button'
import { ParamInput } from '../reports/ParamInput'
import { initialValues, isEmptyValue } from '../../lib/reportFormat'
import type { Card, ReportBinding } from '../../types/card'
import type { ParamValue, Report } from '../../types/report'

const VISIBILITY_NOTE: Record<Report['visibility'], string> = {
  system: 'Standard', shared: 'Shared', private: 'Mine',
}

/** Pick a report for a table card and the criteria it opens with. */
export function ConnectReportDialog({
  card, reports, loadOptions, onSubmit, onClose, busy = false, error = null,
}: {
  card: Card
  reports: Report[]
  loadOptions?: (reportId: string, name: string, values: Record<string, ParamValue>) => Promise<string[]>
  onSubmit: (p: { title: string; binding: ReportBinding }) => void
  onClose: () => void
  busy?: boolean
  error?: string | null
}) {
  const existing = card.report_binding ?? null
  const [reportId, setReportId] = useState(existing?.report_id ?? '')
  const report = reports.find((r) => r.id === reportId)
  const [values, setValues] = useState<Record<string, ParamValue>>(
    () => (report ? initialValues(report.params, existing?.params) : {}))
  const [title, setTitle] = useState(existing ? card.title : '')
  // An exception table: the column that says red / amber / green, and breached rows only.
  const [ragColumn, setRagColumn] = useState(existing?.rag_column ?? '')
  const [breachedOnly, setBreachedOnly] = useState(existing?.only === 'breached')

  const byCategory = useMemo(() => {
    const groups = new Map<string, Report[]>()
    for (const r of reports) groups.set(r.category, [...(groups.get(r.category) ?? []), r])
    return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b))
  }, [reports])

  function choose(id: string) {
    setReportId(id)
    const r = reports.find((x) => x.id === id)
    setValues(r ? initialValues(r.params, undefined) : {})
    if (r) setTitle(r.name)
    setRagColumn('')
    setBreachedOnly(false)
  }

  const missing = report?.params.filter((p) => p.required && isEmptyValue(values[p.name])) ?? []
  const canConnect = !!report && title.trim() !== '' && missing.length === 0 && !busy

  const label = { display: 'block', fontSize: 12, fontWeight: 600, color: 'var(--text-soft)', marginBottom: 4 }
  const field = { width: '100%', padding: '8px 10px', borderRadius: 8, border: '1px solid var(--border)', fontSize: 13 }
  const row = { marginBottom: 14 }

  return (
    <Modal open onClose={onClose} title="Connect to report" subtitle={card.title}>
      <div style={{ minWidth: 380, maxWidth: 520 }}>
        <div style={row}>
          <label style={label} htmlFor="cr-report">Report</label>
          <select id="cr-report" aria-label="Report" style={field} value={reportId} onChange={(e) => choose(e.target.value)}>
            <option value="" disabled>Choose a report…</option>
            {byCategory.map(([cat, rs]) => (
              <optgroup key={cat} label={cat}>
                {rs.map((r) => <option key={r.id} value={r.id}>{r.name} · {VISIBILITY_NOTE[r.visibility]}</option>)}
              </optgroup>
            ))}
          </select>
          {reports.length === 0 && (
            <div style={{ fontSize: 12, color: 'var(--text-faint)', marginTop: 4 }}>
              No reports yet. Reports are set up in the Control Tower config app.
            </div>
          )}
          {report?.description && (
            <div style={{ fontSize: 12, color: 'var(--text-faint)', marginTop: 5 }}>{report.description}</div>
          )}
        </div>

        {report && report.params.length > 0 && (
          <div style={row}>
            <span style={label}>Opens with</span>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {report.params.map((p) => (
                <div key={p.name}>
                  <ParamInput param={p} value={values[p.name]} style={{ width: '100%', fontSize: 13, padding: '7px 9px' }}
                    loadOptions={loadOptions ? (name) => loadOptions(report.id, name, values) : undefined}
                    onChange={(v) => setValues((prev) => {
                      const next = { ...prev }
                      if (isEmptyValue(v)) delete next[p.name]
                      else next[p.name] = v
                      return next
                    })} />
                  {p.help && <div style={{ fontSize: 11, color: 'var(--text-faint)', marginTop: 3 }}>{p.help}</div>}
                </div>
              ))}
            </div>
            <div style={{ fontSize: 11, color: 'var(--text-faint)', marginTop: 6 }}>
              Anyone viewing the board can change these on the card; this is where it starts.
            </div>
          </div>
        )}

        {report && report.columns.length > 0 && (
          <div style={row}>
            <label style={label} htmlFor="cr-rag">Red / amber / green column</label>
            <select id="cr-rag" aria-label="RAG column" style={field} value={ragColumn}
              onChange={(e) => { setRagColumn(e.target.value); if (!e.target.value) setBreachedOnly(false) }}>
              <option value="">None — an ordinary table</option>
              {report.columns.filter((c) => c.format !== 'spark').map((c) => <option key={c.k} value={c.k}>{c.label}</option>)}
            </select>
            <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, marginTop: 8,
              cursor: ragColumn ? 'pointer' : 'default', color: ragColumn ? undefined : 'var(--text-faint)' }}>
              <input type="checkbox" aria-label="Breached rows only" checked={breachedOnly} disabled={!ragColumn}
                onChange={(e) => setBreachedOnly(e.target.checked)} />
              Breached rows only (red and amber); viewers can show the rest
            </label>
          </div>
        )}

        <div style={row}>
          <label style={label} htmlFor="cr-title">Title</label>
          <input id="cr-title" aria-label="Title" style={field} value={title} onChange={(e) => setTitle(e.target.value)} />
        </div>

        {missing.length > 0 && (
          <div style={{ color: 'var(--text-faint)', fontSize: 12, marginBottom: 10 }}>
            Needs: {missing.map((p) => p.label).join(', ')}
          </div>
        )}
        {error && <div style={{ color: 'var(--neg)', fontSize: 12, marginBottom: 10 }}>{error}</div>}

        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 6 }}>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button disabled={!canConnect}
            onClick={() => onSubmit({ title: title.trim(), binding: {
              report_id: reportId, params: values, sort: existing?.report_id === reportId ? existing.sort ?? null : null,
              ...(ragColumn ? { rag_column: ragColumn, only: breachedOnly ? 'breached' : 'all' } : {}),
            } })}>
            Connect
          </Button>
        </div>
      </div>
    </Modal>
  )
}
