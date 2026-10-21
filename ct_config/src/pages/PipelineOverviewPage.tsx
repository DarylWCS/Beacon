import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { PageHeader } from '../components/common/PageHeader';
import { Badge } from '../components/common/Badge';
import { LoadingSpinner } from '../components/common/LoadingSpinner';
import { Modal } from '../components/common/Modal';
import { usePipeline } from '../hooks/useSchema';
import type { PipelineLayer, PipelineObject } from '../types/schema';
import { objectHref } from './schema/common';

interface LayerInfo {
  key: PipelineLayer;
  title: string;
  role: string;
  color: string;
  about: string;
}

const LAYERS: Record<PipelineLayer, LayerInfo> = {
  csnx: {
    key: 'csnx', title: 'CSnx', role: 'Warehouse system (source)', color: '#64748b',
    about: 'The CSnx WMS. Each enabled cdc feed captures one source table: DB2 changes through SQL '
      + 'Replication, or daily CSV snapshots diffed by ct-csv-feed (the pallet tables come from the '
      + 'audit files). Every change lands in ct_master.',
  },
  ct_master: {
    key: 'ct_master', title: 'ct_master', role: 'Replicas of the source tables', color: '#6366f1',
    about: 'One replica per source table: <t>_raw keeps every change as history, <t>_current the '
      + 'latest version of each key, and the v_ / vh_ views read them. Also the pallet end-of-day '
      + 'snapshots.',
  },
  ct_reporting: {
    key: 'ct_reporting', title: 'ct_reporting', role: 'What reports and Beacon read', color: '#0d9488',
    about: 'The reading layer for reports, Beacon, Power BI and OData: rv_ / rh_ views over each '
      + 'replica, curated dv_ views that join them into business facts, and the kv_ measure views. '
      + 'Readers only see their own tenant.',
  },
  ct_metric: {
    key: 'ct_metric', title: 'ct_metric', role: 'Pre-aggregated measures', color: '#8b5cf6',
    about: 'agg_<id> tables, filled every few minutes by a refreshable materialized view from the '
      + "measure's source view. The measure's kv_ view in ct_reporting reads them.",
  },
};

const KIND_LABEL: Record<string, string> = {
  'db2 table': 'DB2 table', 'csv file': 'CSV feed', table: 'table', view: 'view',
  materialized_view: 'MV', dictionary: 'dictionary',
};

function plural(n: number, word: string) {
  if (n === 1) return `1 ${word}`;
  return `${n.toLocaleString()} ${word.endsWith('y') ? `${word.slice(0, -1)}ies` : `${word}s`}`;
}

/** What the dialog filters on: the naming family where a layer has one, else the kind. */
function family(layer: PipelineLayer, o: PipelineObject): string {
  if (layer === 'ct_reporting') {
    const m = /^(dv|rv|rh|kv)_/.exec(o.name);
    if (m) return `${m[1]}_`;
  }
  if (layer === 'ct_master' && o.kind !== 'materialized_view') {
    if (o.name.startsWith('vh_')) return 'vh_';
    if (o.name.startsWith('v_')) return 'v_';
    if (o.name.endsWith('_raw')) return '_raw';
    if (o.name.endsWith('_current')) return '_current';
  }
  return KIND_LABEL[o.kind] ?? o.kind;
}

function kindCounts(objects: PipelineObject[]): string {
  const counts = new Map<string, number>();
  for (const o of objects) counts.set(o.kind, (counts.get(o.kind) ?? 0) + 1);
  return [...counts.entries()].map(([k, n]) => plural(n, KIND_LABEL[k] ?? k)).join(' · ');
}

function LayerBox({ info, objects, onOpen }: { info: LayerInfo; objects: PipelineObject[]; onOpen: () => void }) {
  return (
    <button
      type="button"
      onClick={onOpen}
      className="text-left"
      style={{
        background: 'var(--c-bg-card)',
        border: '1px solid var(--c-border)',
        borderTop: `4px solid ${info.color}`,
        borderRadius: 10,
        padding: '16px 18px',
        cursor: 'pointer',
        width: '100%',
        minHeight: 112,
        transition: 'box-shadow 0.15s, transform 0.15s',
      }}
      onMouseEnter={(e) => { e.currentTarget.style.boxShadow = '0 6px 18px rgba(0,0,0,0.10)'; }}
      onMouseLeave={(e) => { e.currentTarget.style.boxShadow = 'none'; }}
    >
      <div style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)', fontFamily: info.key === 'csnx' ? undefined : 'monospace' }}>
        {info.title}
      </div>
      <div style={{ fontSize: 12, color: 'var(--c-text-secondary)', marginTop: 2 }}>{info.role}</div>
      <div style={{ fontSize: 11, color: 'var(--c-text-muted)', marginTop: 10 }}>{kindCounts(objects) || 'nothing yet'}</div>
    </button>
  );
}

/** A labelled arrow between two boxes; `down` and `up` draw it vertically. */
function Arrow({ label, dir = 'right' }: { label: string; dir?: 'right' | 'down' | 'up' }) {
  const vertical = dir !== 'right';
  const line = vertical ? (
    <svg width="12" height="40" viewBox="0 0 12 40" aria-hidden>
      <line x1="6" y1={dir === 'down' ? 0 : 6} x2="6" y2={dir === 'down' ? 34 : 40} stroke="var(--c-text-label)" strokeWidth="1.5" />
      <path d={dir === 'down' ? 'M1 32 L6 40 L11 32' : 'M1 8 L6 0 L11 8'} fill="none" stroke="var(--c-text-label)" strokeWidth="1.5" />
    </svg>
  ) : (
    <svg width="100%" height="12" viewBox="0 0 100 12" preserveAspectRatio="none" aria-hidden style={{ display: 'block' }}>
      <line x1="0" y1="6" x2="96" y2="6" stroke="var(--c-text-label)" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
      <path d="M90 1 L100 6 L90 11" fill="none" stroke="var(--c-text-label)" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
    </svg>
  );
  return (
    <div className="flex items-center justify-center" style={{ flexDirection: vertical ? 'row' : 'column', gap: 6, padding: vertical ? 0 : '0 6px' }}>
      {dir === 'up' && <span style={{ fontSize: 11, color: 'var(--c-text-muted)', whiteSpace: 'nowrap' }}>{label}</span>}
      {line}
      {dir !== 'up' && <span style={{ fontSize: 11, color: 'var(--c-text-muted)', whiteSpace: 'nowrap' }}>{label}</span>}
    </div>
  );
}

function LayerDialog({ info, objects, onClose }: { info: LayerInfo; objects: PipelineObject[]; onClose: () => void }) {
  const navigate = useNavigate();
  const [search, setSearch] = useState('');
  const [kind, setKind] = useState('');
  const kinds = useMemo(() => [...new Set(objects.map((o) => family(info.key, o)))].sort(), [objects, info.key]);
  const shown = useMemo(() => {
    const q = search.trim().toLowerCase();
    return objects.filter((o) => (!kind || family(info.key, o) === kind)
      && (!q || o.name.toLowerCase().includes(q) || (o.description ?? '').toLowerCase().includes(q)
        || (o.detail ?? '').toLowerCase().includes(q)));
  }, [objects, search, kind, info.key]);
  const undescribed = objects.filter((o) => !o.description).length;

  const chip = (value: string, label: string) => (
    <button
      key={value || 'all'}
      type="button"
      onClick={() => setKind(value)}
      style={{
        fontSize: 12, padding: '3px 10px', borderRadius: 9999, cursor: 'pointer',
        border: `1px solid ${kind === value ? info.color : 'var(--c-border)'}`,
        background: kind === value ? 'var(--c-bg-active)' : 'transparent',
        color: kind === value ? 'var(--c-text)' : 'var(--c-text-secondary)',
      }}
    >
      {label}
    </button>
  );

  return (
    <Modal open onClose={onClose} title={`${info.title} — ${info.role}`} maxWidth={880}>
      <p style={{ fontSize: 13, color: 'var(--c-text-secondary)', margin: '0 0 12px' }}>{info.about}</p>
      <div className="flex flex-wrap items-center" style={{ gap: 8, marginBottom: 10 }}>
        <input
          className="border rounded px-2 py-1 text-sm"
          style={{ background: 'var(--c-bg-input)', color: 'var(--c-text)', borderColor: 'var(--c-border)', minWidth: 220 }}
          placeholder="Search names and descriptions"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          autoFocus
        />
        {kinds.length > 1 && chip('', 'All')}
        {kinds.length > 1 && kinds.map((k) => chip(k, k))}
        <span style={{ fontSize: 12, color: 'var(--c-text-muted)', marginLeft: 'auto' }}>{shown.length.toLocaleString()} shown</span>
      </div>
      <div style={{ maxHeight: '60vh', overflowY: 'auto', border: '1px solid var(--c-border-light)', borderRadius: 8 }}>
        {shown.length === 0 && (
          <p style={{ fontSize: 13, color: 'var(--c-text-muted)', padding: 16, margin: 0 }}>Nothing matches.</p>
        )}
        {shown.map((o) => {
          const href = o.link ?? (info.key === 'csnx' ? null : objectHref(o.id));
          return (
            <div
              key={o.id}
              role={href ? 'button' : undefined}
              onClick={href ? () => navigate(href) : undefined}
              style={{ padding: '8px 12px', borderBottom: '1px solid var(--c-border-light)', cursor: href ? 'pointer' : 'default' }}
              onMouseEnter={(e) => { e.currentTarget.style.background = 'var(--c-bg-hover)'; }}
              onMouseLeave={(e) => { e.currentTarget.style.background = 'transparent'; }}
            >
              <div className="flex items-center" style={{ gap: 8 }}>
                <span style={{ fontFamily: 'monospace', fontSize: 12, color: 'var(--c-text)' }}>{o.name}</span>
                <Badge>{KIND_LABEL[o.kind] ?? o.kind}</Badge>
                {o.detail && <span style={{ fontSize: 11, color: 'var(--c-text-muted)', fontFamily: 'monospace' }}>{o.detail}</span>}
              </div>
              <div style={{ fontSize: 12, marginTop: 2, color: o.description ? 'var(--c-text-secondary)' : 'var(--c-text-label)', fontStyle: o.description ? 'normal' : 'italic' }}>
                {o.description ?? 'No description yet'}
              </div>
            </div>
          );
        })}
      </div>
      {undescribed > 0 && info.key !== 'csnx' && (
        <p style={{ fontSize: 12, color: 'var(--c-text-muted)', margin: '10px 0 0' }}>
          {plural(undescribed, 'object')} without a description: open one to add it on its Schema page.
        </p>
      )}
    </Modal>
  );
}

export function PipelineOverviewPage() {
  const { data, isLoading, error } = usePipeline();
  const [open, setOpen] = useState<PipelineLayer | null>(null);

  if (isLoading) {
    return (
      <div className="flex items-center justify-center" style={{ padding: '64px 0' }}>
        <LoadingSpinner size="lg" />
      </div>
    );
  }

  const objects = (k: PipelineLayer) => data?.[k] ?? [];
  const box = (k: PipelineLayer) => <LayerBox info={LAYERS[k]} objects={objects(k)} onOpen={() => setOpen(k)} />;

  return (
    <div>
      <PageHeader
        title="Pipeline"
        description="How warehouse data flows from CSnx into ClickHouse. Click a box to see its objects."
      />
      {error && (
        <p style={{ fontSize: 13, color: '#dc2626', marginBottom: 16 }}>Could not load the pipeline: {String((error as Error).message ?? error)}</p>
      )}

      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'minmax(160px, 1fr) 140px minmax(160px, 1fr) 90px minmax(160px, 1fr) 190px',
          gridTemplateRows: 'auto auto auto',
          alignItems: 'center',
          maxWidth: 1100,
        }}
      >
        <div style={{ gridColumn: 1, gridRow: 1 }}>{box('csnx')}</div>
        <div style={{ gridColumn: 2, gridRow: 1 }}><Arrow label="changes (CDC / CSV)" /></div>
        <div style={{ gridColumn: 3, gridRow: 1 }}>{box('ct_master')}</div>
        <div style={{ gridColumn: 4, gridRow: 1 }}><Arrow label="views" /></div>
        <div style={{ gridColumn: 5, gridRow: 1 }}>{box('ct_reporting')}</div>
        <div style={{ gridColumn: 6, gridRow: 1, paddingLeft: 12 }}>
          <Arrow label="Beacon · reports · Power BI" />
        </div>

        <div className="flex justify-center" style={{ gridColumn: 5, gridRow: 2, gap: 28, padding: '8px 0' }}>
          <Arrow dir="down" label="pre-aggregate" />
          <Arrow dir="up" label="kv_ views" />
        </div>
        <div style={{ gridColumn: 5, gridRow: 3 }}>{box('ct_metric')}</div>
      </div>

      {open && <LayerDialog info={LAYERS[open]} objects={objects(open)} onClose={() => setOpen(null)} />}
    </div>
  );
}
