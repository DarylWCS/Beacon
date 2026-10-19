import { NavLink } from 'react-router-dom';
import { Badge } from '../../components/common/Badge';
import type { SchemaStatus } from '../../types/schema';

const TABS = [
  { to: '/schema', label: 'Overview', end: true },
  { to: '/schema/objects', label: 'Objects', end: false },
  { to: '/schema/targets', label: 'Targets', end: false },
];

/** The Schema area's own tabs, under the page header. */
export function SchemaTabs() {
  return (
    <div className="flex" style={{ gap: 4, marginBottom: 16, borderBottom: '1px solid var(--c-border)' }}>
      {TABS.map((t) => (
        <NavLink
          key={t.to}
          to={t.to}
          end={t.end}
          style={({ isActive }) => ({
            padding: '8px 12px',
            fontSize: 13,
            fontWeight: isActive ? 600 : 500,
            color: isActive ? 'var(--c-accent)' : 'var(--c-text-secondary)',
            borderBottom: isActive ? '2px solid var(--c-accent)' : '2px solid transparent',
            marginBottom: -1,
          })}
        >
          {t.label}
        </NavLink>
      ))}
    </div>
  );
}

const STATUS_VARIANT = {
  ok: 'success', missing: 'danger', drifted: 'warning', extra: 'purple',
} as const;

export function StatusBadge({ status }: { status?: SchemaStatus | null }) {
  if (!status) return <span style={{ color: 'var(--c-text-muted)' }}>not checked</span>;
  return <Badge variant={STATUS_VARIANT[status]}>{status}</Badge>;
}

export function FileMatch({ value }: { value?: boolean | null }) {
  if (value === true) return <Badge variant="success">matches file</Badge>;
  if (value === false) return <Badge variant="warning">differs from file</Badge>;
  return null;
}

export function when(iso: string | null | undefined): string {
  if (!iso) return 'never';
  return new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

export const objectHref = (id: string) => `/schema/objects/${encodeURIComponent(id)}`;

export function Card({ children }: { children: React.ReactNode }) {
  return (
    <div style={{ background: 'var(--c-bg-card)', border: '1px solid var(--c-border)', borderRadius: 12, padding: 16 }}>
      {children}
    </div>
  );
}

export function CheckLog({ lines, error }: { lines: string[]; error?: string | null }) {
  if (!lines.length && !error) return null;
  return (
    <pre style={{
      background: 'var(--c-bg-subtle)', borderRadius: 8, padding: 10, fontSize: 12, maxHeight: 220,
      overflow: 'auto', margin: '12px 0', color: 'var(--c-text-secondary)',
    }}>
      {lines.join('\n')}
      {error && <span style={{ color: '#dc2626' }}>{`\n${error}`}</span>}
    </pre>
  );
}
