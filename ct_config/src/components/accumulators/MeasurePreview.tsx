import type { MeasurePreview as Preview } from '../../types/accumulator';
import { DETAIL_LEVEL_LABELS } from '../../lib/constants';

function cell(v: unknown): string {
  if (v === null || v === undefined) return '';
  if (typeof v === 'number') return Number.isInteger(v) ? v.toLocaleString() : v.toLocaleString(undefined, { maximumFractionDigits: 4 });
  return String(v);
}

export function MeasurePreview({ preview }: { preview: Preview }) {
  const label = { fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase' as const, letterSpacing: '0.04em' };
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      <div className="flex" style={{ gap: 24, flexWrap: 'wrap' }}>
        <div>
          <div style={label}>Last 7 days</div>
          <div style={{ fontSize: 22, fontWeight: 600, color: 'var(--c-text)', fontVariantNumeric: 'tabular-nums' }}>
            {preview.total_7d === null ? '—' : cell(preview.total_7d)}
          </div>
        </div>
        <div>
          <div style={label}>Detail level</div>
          <div style={{ fontSize: 14, color: 'var(--c-text)', marginTop: 6 }}>{DETAIL_LEVEL_LABELS[preview.detail_level]}</div>
        </div>
        <div>
          <div style={label}>Served as</div>
          <div style={{ fontSize: 14, color: 'var(--c-text)', marginTop: 6 }}>
            {preview.would_preaggregate ? `Pre-aggregated, every ${preview.refresh_minutes} min` : 'View, read live'}
          </div>
        </div>
      </div>

      {preview.warnings.map((w) => (
        <p key={w} style={{ fontSize: 12, color: '#ca8a04', margin: 0 }}>{w}</p>
      ))}

      <div>
        <div style={{ ...label, marginBottom: 6 }}>Latest rows of the view</div>
        <div style={{ overflowX: 'auto', border: '1px solid var(--c-border)', borderRadius: 8 }}>
          <table style={{ borderCollapse: 'collapse', fontSize: 12, width: '100%' }}>
            <thead>
              <tr>
                {preview.columns.map((c) => (
                  <th key={c.name} title={c.type} style={{ textAlign: 'left', padding: '6px 10px', borderBottom: '1px solid var(--c-border)', color: 'var(--c-text-muted)', whiteSpace: 'nowrap', fontWeight: 500 }}>
                    {c.name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {preview.rows.length === 0 ? (
                <tr><td colSpan={preview.columns.length} style={{ padding: 10, color: 'var(--c-text-muted)' }}>No rows.</td></tr>
              ) : preview.rows.map((r, i) => (
                <tr key={i}>
                  {r.map((v, j) => (
                    <td key={j} style={{ padding: '5px 10px', borderBottom: '1px solid var(--c-border)', whiteSpace: 'nowrap', fontVariantNumeric: 'tabular-nums', color: 'var(--c-text)' }}>
                      {cell(v)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <details>
        <summary style={{ cursor: 'pointer', fontSize: 12, color: 'var(--c-text-secondary)' }}>Generated SQL</summary>
        <pre style={{ marginTop: 8, padding: 12, background: 'var(--c-bg-subtle)', borderRadius: 8, fontSize: 11, overflowX: 'auto', whiteSpace: 'pre' }}>
          {preview.sql}
        </pre>
      </details>
    </div>
  );
}
