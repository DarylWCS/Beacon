import type { ReportColumn, ReportRunResponse } from '../../types/report';

function formatCell(value: unknown, col: ReportColumn): string {
  if (value === null || value === undefined) return '';
  if (typeof value === 'number') {
    if (col.format === 'integer') return Math.round(value).toLocaleString();
    if (col.format === 'decimal') return value.toLocaleString(undefined, { maximumFractionDigits: 2 });
    // Same as Beacon (ct_ui/src/lib/reportFormat.ts): the value is already a percentage.
    if (col.format === 'percent') return `${value.toLocaleString(undefined, { maximumFractionDigits: 2 })}%`;
  }
  if (col.format === 'datetime') return String(value).slice(0, 16);
  return typeof value === 'object' ? JSON.stringify(value) : String(value).trim();
}

const th: React.CSSProperties = {
  padding: '8px 12px', fontSize: 11, fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.05em',
  color: 'var(--c-text-label)', borderBottom: '1px solid var(--c-border)', whiteSpace: 'nowrap',
};
const td: React.CSSProperties = {
  padding: '6px 12px', fontSize: 12, color: 'var(--c-text)', borderBottom: '1px solid var(--c-border-light)',
  whiteSpace: 'nowrap',
};

/**
 * A test run's rows under the form's column labels. `columns` is the form's current
 * column list (labels/formats being edited); the run's own columns fill any gaps.
 */
export function ReportResultsTable({ result, columns }: { result: ReportRunResponse; columns: ReportColumn[] }) {
  const byKey = new Map(columns.map((c) => [c.k, c]));
  const shown = result.columns.map((c) => byKey.get(c.k) ?? c);
  const applied = Object.entries(result.applied ?? {});

  return (
    <div data-testid="report-results">
      <p style={{ fontSize: 12, color: 'var(--c-text-muted)', margin: '0 0 8px' }}>
        {result.rows.length} row{result.rows.length === 1 ? '' : 's'} in {result.elapsed_ms} ms
        {result.has_more && <span style={{ color: '#ca8a04' }}> · more rows available</span>}
        {applied.length > 0 && (
          <span> · showing {applied.map(([k, v]) => `${k}: ${typeof v === 'object' ? JSON.stringify(v) : String(v)}`).join(', ')}</span>
        )}
      </p>
      {result.rows.length === 0 ? (
        <p style={{ fontSize: 13, color: 'var(--c-text-muted)' }}>No rows match.</p>
      ) : (
        <div style={{ overflowX: 'auto', border: '1px solid var(--c-border)', borderRadius: 8, maxHeight: 420 }}>
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead style={{ position: 'sticky', top: 0, background: 'var(--c-bg-subtle)' }}>
              <tr>
                {shown.map((c) => (
                  <th key={c.k} style={{ ...th, textAlign: c.align }}>{c.label}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {result.rows.map((row, i) => (
                <tr key={i}>
                  {shown.map((c, j) => (
                    <td key={c.k} style={{ ...td, textAlign: c.align }}>{formatCell(row[j], c)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
