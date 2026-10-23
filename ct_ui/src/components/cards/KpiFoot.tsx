import type { ReactNode } from 'react'
import { clockTime } from '../../lib/format'

/** The one footer line of a KPI card: what the change is against, and when it is from. */
export function KpiFoot({ left, title, asOf, stale = false }: {
  left: ReactNode; title?: string; asOf?: string | null; stale?: boolean
}) {
  const time = clockTime(asOf)
  return (
    <div data-testid="kpi-foot" style={{ display: 'flex', justifyContent: 'space-between', gap: 8, fontSize: 'var(--fs-sm)', color: 'var(--text-faint)', minWidth: 0 }}>
      <span style={{ minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={title}>{left}</span>
      {time && (
        <span data-testid="kpi-time" className="mono"
          style={{ flex: 'none', color: stale ? 'var(--warn)' : undefined }}
          title={stale ? `Stale: last updated ${time}` : `as of ${time}`}>
          {stale ? `stale ${time}` : time}
        </span>
      )}
    </div>
  )
}
