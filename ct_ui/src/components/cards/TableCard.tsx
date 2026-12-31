import { Sparkline } from '../charts/Sparkline'
import { SparkBars } from '../charts/SparkBars'
import { Pill, RAG_TONE, type PillTone } from '../ui/Pill'
import type { Rag, TableData, TableCol } from '../../types/card'

const STATUS_TONE: Record<string, PillTone> = { ok: 'pos', low: 'warn', out: 'neg' }

/** A status cell: the word in a pale pill of its status colour. */
function StatusCell({ kind, label }: { kind: string; label: string }) {
  return <span data-status={kind}><Pill tone={STATUS_TONE[kind]}>{label}</Pill></span>
}

/** A RAG cell: the word in a pale red, amber or green pill. */
export function RagCell({ value }: { value: unknown }) {
  const word = String(value ?? '').trim()
  if (!word) return null
  const rag = word.toLowerCase()
  return <span data-rag={rag} style={{ textTransform: 'capitalize' }}><Pill tone={RAG_TONE[rag as Rag]}>{word}</Pill></span>
}

/** "12 breached · 188 OK hidden", with a toggle the viewer uses without saving. */
export function BreachedFooter({ shown, hidden, only, onToggle }: {
  shown: number; hidden?: number | null; only: 'breached' | 'all'; onToggle?: (next: 'breached' | 'all') => void
}) {
  return (
    <div data-testid="breached-footer" style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12,
      color: 'var(--text-faint)', marginTop: 8 }}>
      <span style={{ flex: 1 }}>
        {only === 'breached'
          ? `${shown.toLocaleString()} breached${hidden != null ? ` · ${hidden.toLocaleString()} OK hidden` : ''}`
          : `${shown.toLocaleString()} rows, breaches first`}
      </span>
      {onToggle && (
        <button type="button" className="btn-outline sm" onClick={() => onToggle(only === 'breached' ? 'all' : 'breached')}>
          {only === 'breached' ? 'Show all' : 'Breached only'}
        </button>
      )}
    </div>
  )
}

function cell(col: TableCol, row: Record<string, unknown>) {
  if (col.type === 'rag') return <RagCell value={row[col.k]} />
  if (col.type === 'pill') {
    const [kind, label] = row[col.k] as [string, string]
    return <StatusCell kind={kind} label={label} />
  }
  if (col.type === 'spark') {
    const values = Array.isArray(row[col.k]) ? (row[col.k] as unknown[]).map((v) => (typeof v === 'number' ? v : 0)) : []
    return (
      <span data-testid="table-spark" title={values.join(' · ')} style={{ display: 'inline-block', verticalAlign: 'middle' }}>
        {col.spark_style === 'bar'
          ? <SparkBars values={values} w={96} h={24} />
          : <Sparkline values={values} w={96} h={24} fill={false} />}
      </span>
    )
  }
  return <>{row[col.k] as string}</>
}

export function TableCard({ data, onToggleOnly }: {
  data: TableData
  /** An exception table's breached / all toggle (not saved); without it, no toggle. */
  onToggleOnly?: (next: 'breached' | 'all') => void
}) {
  const nameKey = data.cols[1]?.k
  return (
    <div>
    <div className="scroll" style={{ overflowX: 'auto', margin: '0 -4px' }}>
      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 14 }}>
        <thead>
          <tr>
            {data.cols.map((c) => (
              <th key={c.k} style={{
                textAlign: c.align || 'left', padding: '0 10px 8px', fontSize: 'var(--fs-meta)',
                color: 'var(--text-soft)', fontWeight: 500, whiteSpace: 'nowrap',
                borderBottom: '1px solid var(--border)',
              }}>{c.label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.rows.map((row, ri) => (
            <tr key={ri} className="tr-hover"
              style={{ borderBottom: ri < data.rows.length - 1 ? '1px solid var(--border-soft)' : 'none' }}>
              {data.cols.map((c) => (
                <td key={c.k} style={{
                  textAlign: c.align || 'left', padding: '10px', whiteSpace: 'nowrap',
                  fontFamily: c.mono ? 'var(--font-mono)' : 'inherit',
                  color: c.mono ? 'var(--text-soft)' : 'var(--text)',
                  fontWeight: c.k === nameKey ? 500 : 400,
                }}>{cell(c, row)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
    {data.only && (
      <BreachedFooter shown={data.rows.length} hidden={data.hiddenCount} only={data.only} onToggle={onToggleOnly} />
    )}
    </div>
  )
}
