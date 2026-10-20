import { useState } from 'react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { Badge } from '../../components/common/Badge';
import { DataTable, type Column } from '../../components/common/DataTable';
import { schemaApi } from '../../api/schema';
import {
  useAddSchemaTarget, useSchemaMutation, useDeleteSchemaTarget, useSchemaCheck, useSchemaRuns, useSchemaTargetSuggestions,
  useSchemaTargets, useUpdateSchemaTarget,
} from '../../hooks/useSchema';
import type { SchemaEnvironment, SchemaTarget } from '../../types/schema';
import { Card, CheckLog, SchemaTabs, when } from './common';

const ENVIRONMENTS: SchemaEnvironment[] = ['development', 'test', 'production'];

function AddTarget() {
  const { data: suggestions = [] } = useSchemaTargetSuggestions();
  const add = useAddSchemaTarget();
  const [connectionId, setConnectionId] = useState('');
  const [environment, setEnvironment] = useState<SchemaEnvironment>('test');
  if (!suggestions.length) return null;
  return (
    <Card>
      <div style={{ fontSize: 14, fontWeight: 600, marginBottom: 8 }}>Add a target</div>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <select className="border rounded px-2 py-1" value={connectionId} onChange={(e) => setConnectionId(e.target.value)}>
          <option value="">ClickHouse connection…</option>
          {suggestions.map((s) => (
            <option key={s.connection_id} value={s.connection_id}>
              {s.name} ({s.user}@{s.host}){s.designated_event_connection ? ' — event connection' : ''}
            </option>
          ))}
        </select>
        <select className="border rounded px-2 py-1" value={environment} onChange={(e) => setEnvironment(e.target.value as SchemaEnvironment)}>
          {ENVIRONMENTS.map((e) => <option key={e} value={e}>{e}</option>)}
        </select>
        <Button size="sm" disabled={!connectionId} loading={add.isPending}
                onClick={() => add.mutate({ connection_id: connectionId, environment }, { onSuccess: () => setConnectionId('') })}>
          Add
        </Button>
      </div>
      <div style={{ fontSize: 12, color: 'var(--c-text-muted)', marginTop: 6 }}>
        A target is read with the connection&apos;s own sign-in, so pick one that can see every database
        (on Cloud, <code>default</code>; not the OData reader). The first target becomes the reference.
      </div>
      {add.error && <div style={{ color: '#dc2626', fontSize: 12, marginTop: 6 }}>{String(add.error.message)}</div>}
    </Card>
  );
}

function Runs({ targetId }: { targetId: string }) {
  const { data: runs = [] } = useSchemaRuns(targetId);
  return (
    <div style={{ marginTop: 8 }}>
      {runs.length === 0 && <div style={{ fontSize: 13 }}>No runs yet.</div>}
      {runs.map((r) => (
        <details key={r.id} style={{ fontSize: 13, marginBottom: 4 }}>
          <summary style={{ cursor: 'pointer' }}>
            {when(r.started_at)} · {r.kind} · {r.ok ? <Badge variant="success">ok</Badge> : <Badge variant="warning">problems</Badge>}
            {r.error && <span style={{ color: '#dc2626' }}> {r.error}</span>}
          </summary>
          <pre style={{ fontSize: 12, background: 'var(--c-bg-subtle)', padding: 8, borderRadius: 6, overflow: 'auto' }}>{r.output}</pre>
        </details>
      ))}
    </div>
  );
}

export function SchemaTargetsPage() {
  const { data: targets = [], isLoading } = useSchemaTargets();
  const update = useUpdateSchemaTarget();
  const del = useDeleteSchemaTarget();
  const check = useSchemaCheck();
  const init = useSchemaMutation((id: string) => schemaApi.initTarget(id));
  const [open, setOpen] = useState<string | null>(null);

  const columns: Column<SchemaTarget>[] = [
    { key: 'name', header: 'Target', render: (t) => <span style={{ fontWeight: 600 }}>{t.name}</span> },
    { key: 'host', header: 'Server', render: (t) => <span className="text-xs">{t.host}</span> },
    {
      key: 'env', header: 'Environment', render: (t) => (
        <select className="border rounded px-1 py-0.5 text-sm" value={t.environment} onClick={(e) => e.stopPropagation()}
                onChange={(e) => update.mutate({ id: t.id, data: { environment: e.target.value as SchemaEnvironment } })}>
          {ENVIRONMENTS.map((e) => <option key={e} value={e}>{e}</option>)}
        </select>
      ),
    },
    {
      key: 'ref', header: 'Reference', render: (t) => t.is_reference
        ? <Badge variant="purple">reference</Badge>
        : <button className="text-xs" style={{ color: 'var(--c-accent)' }}
                  onClick={(e) => { e.stopPropagation(); update.mutate({ id: t.id, data: { is_reference: true } }); }}>
            Make reference
          </button>,
    },
    { key: 'ch', header: 'ClickHouse', render: (t) => t.ch_version ?? '?' },
    { key: 'ver', header: 'Schema version', render: (t) => t.has_ledger ? (t.schema_version ?? '—') : 'not initialised' },
    { key: 'pending', header: 'Pending', render: (t) => t.has_ledger ? t.pending.length : '' },
    { key: 'checked', header: 'Last check', render: (t) => when(t.last_check_at) },
    {
      key: 'actions', header: '', render: (t) => (
        <div className="flex items-center gap-2" onClick={(e) => e.stopPropagation()}>
          <Button size="sm" variant="secondary" loading={check.running === t.id} disabled={!!check.running}
                  onClick={() => check.run(t.id)}>Check</Button>
          {!t.has_ledger && (
            <Button size="sm" variant="secondary" loading={init.isPending && init.variables === t.id}
                    title="Create ct_admin and Houseplant's ledger, and count what is there now as version 0"
                    onClick={() => { if (confirm(`Initialise the migration ledger on ${t.name}? It creates ct_admin.schema_migrations there.`)) init.mutate(t.id); }}>
              Initialise
            </Button>
          )}
          <Button size="sm" variant="ghost"
                  onClick={() => { if (confirm(`Forget target ${t.name}? Nothing on the server changes.`)) del.mutate(t.id); }}>
            Remove
          </Button>
        </div>
      ),
    },
  ];

  return (
    <div className="p-6">
      <PageHeader title="Schema" description="ClickHouse servers the schema manager checks (and, from Phase 2, deploys to)." />
      <SchemaTabs />
      <div style={{ display: 'grid', gap: 16 }}>
        <DataTable columns={columns} data={targets} loading={isLoading} keyExtractor={(t) => t.id}
                   onRowClick={(t) => setOpen(open === t.id ? null : t.id)}
                   emptyTitle="No targets" emptyDescription="Add the server the event connection points at first; it becomes the reference." />
        <CheckLog lines={check.log} error={check.error} />
        {init.error && <div style={{ color: '#dc2626', fontSize: 12 }}>{String(init.error.message)}</div>}
        {open && (
          <Card>
            <div style={{ fontSize: 14, fontWeight: 600 }}>Run log — {targets.find((t) => t.id === open)?.name}</div>
            <Runs targetId={open} />
          </Card>
        )}
        <AddTarget />
        <div style={{ fontSize: 12, color: 'var(--c-text-muted)' }}>
          Bootstrap (building an empty server) arrives in Phase 4. Data is never part of it: seeding stays
          Seed Now per feed, or <code>scripts/rebuild_replica_tables.py</code>.
        </div>
      </div>
    </div>
  );
}
