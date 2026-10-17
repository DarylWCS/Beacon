import type { ReportColumn, ReportRunResponse } from '../../types/report';

/** A sparkline cell, drawn small. (ct-config has no chart library; Beacon draws the same.) */
function Spark({ values, style = 'line' }: { values: unknown; style?: 'line' | 'bar' }) {
  if (!Array.isArray(values) || values.length < 2) return null;
  const nums = values.map((v) => (typeof v === 'number' ? v : 0));
  const w = 72, h = 20, max = Math.max(...nums), min = Math.min(...nums), rng = max - min || 1;
  if (style === 'bar') {
    // From a zero line, as Beacon draws them (ct_ui SparkBars).
    const lo = Math.min(0, min), hi = Math.max(0, max), r = hi - lo || 1;
    const y = (v: number) => 1 + (1 - (v - lo) / r) * (h - 2);
    const slot = w / nums.length;
    return (
      <svg data-testid="spark-bars" width={w} height={h} viewBox={`0 0 ${w} ${h}`} style={{ display: 'block' }}>
        <title>{nums.join(' ')}</title>
        {nums.map((v, i) => (
          <rect key={i} x={i * slot} y={Math.min(y(v), y(0))} width={Math.max(1, slot - 1)}
            height={Math.max(1, Math.abs(y(v) - y(0)))} fill="var(--c-primary, #2563eb)" />
        ))}
      </svg>
    );
  }
  const pts = nums.map((v, i) => `${((i / (nums.length - 1)) * w).toFixed(1)},${(h - 2 - ((v - min) / rng) * (h - 4)).toFixed(1)}`);
  return (
    <svg data-testid="spark" width={w} height={h} viewBox={`0 0 ${w} ${h}`} style={{ display: 'block' }}>
      <title>{nums.join(' ')}</title>
      <polyline points={pts.join(' ')} fill="none" stroke="var(--c-primary, #2563eb)" strokeWidth={1.5} />
    </svg>
  );
}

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
  const seriesErrors = Object.entries(result.series_errors ?? {});

  return (
    <div data-testid="report-results">
      <p style={{ fontSize: 12, color: 'var(--c-text-muted)', margin: '0 0 8px' }}>
        {result.rows.length} row{result.rows.length === 1 ? '' : 's'} in {result.elapsed_ms} ms
        {result.has_more && <span style={{ color: '#ca8a04' }}> · more rows available</span>}
        {applied.length > 0 && (
          <span> · showing {applied.map(([k, v]) => `${k}: ${typeof v === 'object' ? JSON.stringify(v) : String(v)}`).join(', ')}</span>
        )}
      </p>
      {seriesErrors.map(([k, msg]) => (
        <p key={k} role="alert" style={{ fontSize: 12, color: '#b91c1c', margin: '0 0 8px' }}>
          Sparkline {byKey.get(k)?.label ?? k}: {msg}
        </p>
      ))}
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
                    <td key={c.k} style={{ ...td, textAlign: c.align }}>
                      {c.format === 'spark' ? <Spark values={row[j]} style={c.spark_style ?? 'line'} /> : formatCell(row[j], c)}
                    </td>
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
