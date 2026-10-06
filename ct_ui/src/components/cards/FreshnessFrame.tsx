import type { ReactNode } from 'react'
import type { MetricValue } from '../../types/card'

function hhmm(iso: string): string {
  // as_of is warehouse-local wall-clock without a zone; show it as written.
  const m = /T(\d{2}:\d{2})/.exec(iso)
  return m ? m[1] : iso
}

/** Wraps a live metric card: "as of 10:42" underneath, and the card greyed when a
 *  measure behind it has missed two refreshes (plan Task 13, decision D10). */
export function FreshnessFrame({ value, children }: { value: MetricValue; children: ReactNode }) {
  const asOf = value.as_of ? hhmm(value.as_of) : null
  const stale = Boolean(value.stale)
  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%', gap: 4 }}>
      <div data-testid="freshness-body" style={{ flex: 1, minHeight: 0, opacity: stale ? 0.45 : 1, transition: 'opacity .2s' }}>
        {children}
      </div>
      {asOf && (
        <div data-testid="freshness-stamp" title={value.window ? `${value.window.start} to ${value.window.end} (${value.window.timezone})` : undefined}
          style={{ fontSize: 11, textAlign: 'right', color: stale ? 'var(--warn)' : 'var(--text-faint)' }}>
          {stale ? `Stale: last updated ${asOf}` : `as of ${asOf}`}
        </div>
      )}
    </div>
  )
}
