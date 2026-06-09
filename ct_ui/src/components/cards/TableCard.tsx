import { Sparkline } from '../charts/Sparkline'
import { Pill, type PillTone } from '../ui/Pill'
import type { TableData, TableCol } from '../../types/card'

const PILL_TONE: Record<string, PillTone> = { ok: 'pos', low: 'warn', out: 'neg' }

function StatusPill({ kind, label }: { kind: string; label: string }) {
  return (
    <Pill tone={PILL_TONE[kind] ?? 'neutral'}>
      <span style={{ width: 6, height: 6, borderRadius: 999, background: 'currentColor', display: 'inline-block' }} />
      {label}
    </Pill>
  )
}

function cell(col: TableCol, row: Record<string, unknown>) {
  if (col.type === 'pill') {
    const [kind, label] = row[col.k] as [string, string]
    return <StatusPill kind={kind} label={label} />
  }
  if (col.type === 'spark') {
    return (
      <span style={{ display: 'inline-block', verticalAlign: 'middle' }}>
        <Sparkline values={row[col.k] as number[]} w={56} h={20} fill={false} strokeW={1.5} color="var(--gray-400)" />
      </span>
    )
  }
  return <>{row[col.k] as string}</>
}

export function TableCard({ data }: { data: TableData }) {
  const nameKey = data.cols[1]?.k
  return (
    <div className="scroll" style={{ overflowX: 'auto', margin: '0 -4px' }}>
      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
        <thead>
          <tr>
            {data.cols.map((c) => (
              <th key={c.k} className="eyebrow" style={{
                textAlign: c.align || 'left', padding: '0 10px 9px', fontSize: 10.5,
                color: 'var(--text-faint)', fontWeight: 'var(--label-weight)', whiteSpace: 'nowrap',
                borderBottom: '1px solid var(--border)',
              }}>{c.label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.rows.map((row, ri) => (
            <tr key={ri} className="tr-hover"
              style={{ borderBottom: ri < data.rows.length - 1 ? '1px solid var(--gray-100)' : 'none' }}>
              {data.cols.map((c) => (
                <td key={c.k} style={{
                  textAlign: c.align || 'left', padding: '9px 10px', whiteSpace: 'nowrap',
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
  )
}
