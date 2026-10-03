import { Badge } from '../common/Badge';
import type { Accumulator } from '../../types/accumulator';

/** Live, Error or Draft, plus how the measure is served. The error text sits under it. */
export function BuildStatusChip({ measure, showError = false }: { measure: Accumulator; showError?: boolean }) {
  const variant = measure.build_status === 'live' ? 'success' : measure.build_status === 'error' ? 'danger' : 'default';
  const label = measure.build_status === 'live' ? 'Live' : measure.build_status === 'error' ? 'Error' : 'Draft';
  const mode = measure.built_mode === 'preagg'
    ? `Pre-aggregated, every ${measure.effective_refresh_minutes ?? '?'} min`
    : measure.built_mode === 'view' ? 'View' : null;
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
      <div className="flex items-center" style={{ gap: 8, flexWrap: 'wrap' }}>
        <Badge variant={variant}>{label}</Badge>
        {mode && <span style={{ fontSize: 12, color: 'var(--c-text-muted)' }}>{mode}</span>}
        {measure.built_at && (
          <span style={{ fontSize: 12, color: 'var(--c-text-label)' }}>
            built {new Date(measure.built_at).toLocaleString()}
          </span>
        )}
      </div>
      {showError && measure.build_error && (
        <p style={{ fontSize: 12, color: '#dc2626', whiteSpace: 'pre-wrap', margin: 0 }}>{measure.build_error}</p>
      )}
    </div>
  );
}
