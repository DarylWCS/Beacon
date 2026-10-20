import { useState } from 'react';
import { NavLink } from 'react-router-dom';
import { WHO_KEY } from '../../api/client';
import { Badge } from '../../components/common/Badge';
import type { SchemaStatus } from '../../types/schema';

const TABS = [
  { to: '/schema', label: 'Overview', end: true },
  { to: '/schema/objects', label: 'Objects', end: false },
  { to: '/schema/changes', label: 'Changes', end: false },
  { to: '/schema/releases', label: 'Releases', end: false },
  { to: '/schema/catalogue', label: 'Catalogue', end: false },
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

function readWho(): string {
  try { return localStorage.getItem(WHO_KEY) ?? ''; } catch { return ''; }
}

/** Changes record who wrote and approved them. Until ct-api has sign-in the name typed
 *  here is sent with every request (X-CT-User). */
export function WhoBar() {
  const [who, setWho] = useState(readWho());
  const [draft, setDraft] = useState('');
  if (who) {
    return (
      <div style={{ fontSize: 12, color: 'var(--c-text-muted)', marginBottom: 12 }}>
        Working as <strong>{who}</strong>{' '}
        <button className="text-xs" style={{ color: 'var(--c-accent)' }}
                onClick={() => { try { localStorage.removeItem(WHO_KEY); } catch { /* ignore */ } setWho(''); }}>
          change
        </button>
      </div>
    );
  }
  return (
    <div className="flex items-center gap-2 text-sm" style={{ marginBottom: 12 }}>
      <span>Your name, recorded on the changes you write and approve:</span>
      <input className="border rounded px-2 py-1" value={draft} onChange={(e) => setDraft(e.target.value)} />
      <button className="text-sm" style={{ color: 'var(--c-accent)' }} disabled={!draft.trim()}
              onClick={() => { try { localStorage.setItem(WHO_KEY, draft.trim()); } catch { /* ignore */ } setWho(draft.trim()); }}>
        Save
      </button>
    </div>
  );
}

const CHANGE_VARIANT = {
  draft: 'default', review: 'info', approved: 'purple', applied: 'success', failed: 'danger', rolled_back: 'warning',
} as const;

export function ChangeStatusBadge({ status }: { status: keyof typeof CHANGE_VARIANT }) {
  return <Badge variant={CHANGE_VARIANT[status]}>{status.replace('_', ' ')}</Badge>;
}
