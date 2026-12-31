import { useEffect, useState, type CSSProperties } from 'react'
import { DATE_PRESETS, type ParamValue, type ReportParam } from '../../types/report'

const CUSTOM = '__custom__'

/**
 * One selection criterion of a report. Selects and dates apply as soon as they change;
 * text and numbers apply on Enter or when the field loses focus, so the report is not
 * re-run on every keystroke.
 */
export function ParamInput({
  param, value, onChange, loadOptions, style,
}: {
  param: ReportParam
  value: ParamValue | undefined
  onChange: (v: ParamValue) => void
  /** Choices for a select criterion; called once when the control mounts. */
  loadOptions?: (name: string) => Promise<string[]>
  style?: CSSProperties
}) {
  const field: CSSProperties = {
    minHeight: 44, padding: '0 14px', borderRadius: 999, border: '1px solid var(--border-strong)', fontSize: 14,
    background: 'var(--surface)', color: 'var(--text)', minWidth: 0, ...style,
  }
  const label = param.label

  if (param.type === 'select') return <SelectParam {...{ param, value, onChange, loadOptions, field }} />
  if (param.type === 'date_range') return <DateRangeParam {...{ param, value, onChange, field }} />
  if (param.type === 'date') {
    return <input type="date" aria-label={label} style={field} value={(value as string) ?? ''}
      onChange={(e) => onChange(e.target.value || null)} />
  }
  return <DraftInput {...{ param, value, onChange, field }} />
}

function DraftInput({ param, value, onChange, field }: {
  param: ReportParam; value: ParamValue | undefined; onChange: (v: ParamValue) => void; field: CSSProperties
}) {
  const [draft, setDraft] = useState(value === null || value === undefined ? '' : String(value))
  useEffect(() => { setDraft(value === null || value === undefined ? '' : String(value)) }, [value])
  const commit = () => {
    const next = draft.trim()
    const current = value === null || value === undefined ? '' : String(value)
    if (next !== current) onChange(next === '' ? null : param.type === 'number' ? Number(next) : next)
  }
  return (
    <input type={param.type === 'number' ? 'number' : 'search'} aria-label={param.label} style={field}
      placeholder={param.type === 'text' ? `${param.label} contains…` : param.label} value={draft}
      onChange={(e) => setDraft(e.target.value)} onBlur={commit}
      onKeyDown={(e) => { if (e.key === 'Enter') commit() }} />
  )
}

function SelectParam({ param, value, onChange, loadOptions, field }: {
  param: ReportParam; value: ParamValue | undefined; onChange: (v: ParamValue) => void
  loadOptions?: (name: string) => Promise<string[]>; field: CSSProperties
}) {
  const [options, setOptions] = useState<string[]>(param.options ?? [])
  useEffect(() => {
    if (param.options || !loadOptions) return
    let live = true
    loadOptions(param.name).then((o) => { if (live) setOptions(o) }).catch(() => {})
    return () => { live = false }
  }, [param.name, param.options, loadOptions])
  const current = value === null || value === undefined ? '' : String(value)
  const shown = current && !options.includes(current) ? [current, ...options] : options
  return (
    <select aria-label={param.label} style={field} value={current}
      onChange={(e) => onChange(e.target.value || null)}>
      {!param.required && <option value="">{param.label}: all</option>}
      {param.required && !current && <option value="" disabled>{param.label}…</option>}
      {shown.map((o) => <option key={o} value={o}>{o}</option>)}
    </select>
  )
}

function DateRangeParam({ param, value, onChange, field }: {
  param: ReportParam; value: ParamValue | undefined; onChange: (v: ParamValue) => void; field: CSSProperties
}) {
  const isCustom = typeof value === 'object' && value !== null
  const [custom, setCustom] = useState(isCustom)
  const range = isCustom ? (value as { from: string; to: string }) : { from: '', to: '' }
  const [from, setFrom] = useState(range.from)
  const [to, setTo] = useState(range.to)
  const setRange = (f: string, t: string) => {
    setFrom(f)
    setTo(t)
    if (f && t) onChange({ from: f, to: t < f ? f : t })
  }
  return (
    <span style={{ display: 'inline-flex', gap: 6, alignItems: 'center', minWidth: 0 }}>
      <select aria-label={param.label} style={field}
        value={custom ? CUSTOM : typeof value === 'string' ? value : ''}
        onChange={(e) => {
          if (e.target.value === CUSTOM) { setCustom(true); return }
          setCustom(false)
          onChange(e.target.value || null)
        }}>
        {!param.required && <option value="">{param.label}: any</option>}
        {DATE_PRESETS.map((d) => <option key={d.value} value={d.value}>{param.label}: {d.label}</option>)}
        <option value={CUSTOM}>{param.label}: custom…</option>
      </select>
      {custom && (
        <>
          <input type="date" aria-label={`${param.label} from`} style={field} value={from}
            onChange={(e) => setRange(e.target.value, to)} />
          <span style={{ color: 'var(--text-faint)', fontSize: 12 }}>to</span>
          <input type="date" aria-label={`${param.label} to`} style={field} value={to}
            onChange={(e) => setRange(from, e.target.value)} />
        </>
      )}
    </span>
  )
}
