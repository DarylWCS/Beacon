import { useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { PageHeader } from '../../components/common/PageHeader';
import { DataTable, type Column } from '../../components/common/DataTable';
import { Badge } from '../../components/common/Badge';
import { useSchemaObjects, useSchemaTargets } from '../../hooks/useSchema';
import type { SchemaObject } from '../../types/schema';
import { FileMatch, SchemaTabs, StatusBadge, objectHref } from './common';

const DATABASES = ['ct_master', 'ct_reporting', 'ct_metric', 'ct_events', 'ct_plan', 'ct_admin', '_server'];
const KINDS = ['database', 'table', 'view', 'materialized_view', 'dictionary', 'row_policy',
  'role', 'user', 'settings_profile', 'quota', 'grant'];
const LAYERS = ['master', 'reporting', 'metric', 'events', 'plan', 'admin'];
const ORIGINS = ['hand', 'feed', 'measure', 'event', 'tenant', 'service'];
const STATUSES = ['ok', 'missing', 'drifted', 'extra'];

function Filter({ label, value, options, onChange }: {
  label: string; value: string; options: string[]; onChange: (v: string) => void;
}) {
  return (
    <select className="border rounded px-2 py-1 text-sm" value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{label}</option>
      {options.map((o) => <option key={o} value={o}>{o}</option>)}
    </select>
  );
}

export function SchemaObjectsPage() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const { data: targets } = useSchemaTargets();
  const reference = targets?.find((t) => t.is_reference);
  const get = (k: string) => params.get(k) ?? '';
  const target = get('target') || reference?.id || '';
  const filters = {
    database: get('database'), kind: get('kind'), layer: get('layer'), origin: get('origin'),
    status: get('status'), target,
  };
  const { data: objects = [], isLoading } = useSchemaObjects(filters);
  const [search, setSearch] = useState('');

  function set(k: string, v: string) {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v); else next.delete(k);
    setParams(next, { replace: true });
  }

  const shown = useMemo(
    () => objects.filter((o) => !search || o.id.toLowerCase().includes(search.toLowerCase())),
    [objects, search]);

  const columns: Column<SchemaObject>[] = [
    { key: 'name', header: 'Object', render: (o) => <span className="font-mono text-xs">{o.database === '_server' ? o.name : `${o.database}.${o.name}`}</span> },
    { key: 'kind', header: 'Kind', render: (o) => o.kind },
    { key: 'origin', header: 'Origin', render: (o) => o.origin ? <Badge variant={o.origin === 'hand' ? 'info' : 'default'}>{o.origin}</Badge> : null },
    { key: 'status', header: 'Status', render: (o) => <StatusBadge status={o.status} /> },
    { key: 'file', header: 'File', render: (o) => <FileMatch value={o.file_match} /> },
    { key: 'min', header: 'Min CH', render: (o) => o.min_ch_version ?? '' },
  ];

  return (
    <div className="p-6">
      <PageHeader title="Schema" description="Every registered ClickHouse object and its status on the chosen target." />
      <SchemaTabs />
      <div className="flex flex-wrap items-center gap-2 mb-3 text-sm">
        <select className="border rounded px-2 py-1 text-sm" value={target} onChange={(e) => set('target', e.target.value)}>
          {targets?.map((t) => <option key={t.id} value={t.id}>{t.name}{t.is_reference ? ' (reference)' : ''}</option>)}
        </select>
        <Filter label="All databases" value={filters.database} options={DATABASES} onChange={(v) => set('database', v)} />
        <Filter label="All kinds" value={filters.kind} options={KINDS} onChange={(v) => set('kind', v)} />
        <Filter label="All layers" value={filters.layer} options={LAYERS} onChange={(v) => set('layer', v)} />
        <Filter label="All origins" value={filters.origin} options={ORIGINS} onChange={(v) => set('origin', v)} />
        <Filter label="Any status" value={filters.status} options={STATUSES} onChange={(v) => set('status', v)} />
        <input className="border rounded px-2 py-1" placeholder="Search" value={search} onChange={(e) => setSearch(e.target.value)} />
        <span className="text-gray-500">{shown.length} shown</span>
      </div>
      <DataTable
        columns={columns}
        data={shown}
        loading={isLoading}
        keyExtractor={(o) => o.id}
        onRowClick={(o) => { if (o.status !== 'extra') navigate(objectHref(o.id)); }}
        emptyTitle="No objects"
        emptyDescription="Nothing matches these filters."
      />
    </div>
  );
}
