import { useState } from 'react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { DataTable, type Column } from '../../components/common/DataTable';
import { schemaApi } from '../../api/schema';
import { useSchemaMigrations, useSchemaMutation, useSchemaReleases, useSchemaTargets } from '../../hooks/useSchema';
import type { SchemaRelease } from '../../types/schema';
import { Card, SchemaTabs, WhoBar, when } from './common';

export function SchemaReleasesPage() {
  const { data: releases = [], isLoading } = useSchemaReleases();
  const { data: migrations = [] } = useSchemaMigrations();
  const { data: targets = [] } = useSchemaTargets();
  const create = useSchemaMutation(({ tag, notes }: { tag: string; notes: string }) => schemaApi.createRelease(tag, notes));
  const [tag, setTag] = useState('');
  const [notes, setNotes] = useState('');
  const latest = migrations.length ? migrations[migrations.length - 1].version : null;

  /** The newest release whose migration version a target has reached. */
  function releaseOf(version: string | null) {
    return releases.filter((r) => version && r.migration_version <= version)
      .sort((a, b) => b.migration_version.localeCompare(a.migration_version))[0]?.tag ?? '—';
  }

  const columns: Column<SchemaRelease>[] = [
    { key: 'tag', header: 'Release', render: (r) => <span style={{ fontWeight: 600 }}>{r.tag}</span> },
    { key: 'version', header: 'Migration version', render: (r) => <span className="font-mono text-xs">{r.migration_version}</span> },
    { key: 'notes', header: 'Notes', render: (r) => r.notes ?? '' },
    { key: 'by', header: 'By', render: (r) => r.created_by ?? '' },
    { key: 'when', header: 'Created', render: (r) => when(r.created_at) },
    { key: 'file', header: 'Snapshot', render: (r) => <a href={schemaApi.snapshotUrl(r.tag)} style={{ color: 'var(--c-accent)' }}>Download</a> },
  ];

  return (
    <div className="p-6">
      <PageHeader title="Schema" description="A release pins a migration version and writes the whole schema as one SQL file: what a customer runs to build a server by hand." />
      <SchemaTabs />
      <WhoBar />
      <div style={{ display: 'grid', gap: 16 }}>
        <Card>
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <input className="border rounded px-2 py-1" placeholder="v1.0" value={tag} onChange={(e) => setTag(e.target.value)} />
            <input className="border rounded px-2 py-1" style={{ width: 360 }} placeholder="Notes" value={notes} onChange={(e) => setNotes(e.target.value)} />
            <Button size="sm" disabled={!/^v\d+(\.\d+){0,2}$/.test(tag) || !latest} loading={create.isPending}
                    onClick={() => create.mutate({ tag, notes }, { onSuccess: () => { setTag(''); setNotes(''); } })}>
              New release at {latest ?? '…'}
            </Button>
          </div>
          <div style={{ fontSize: 12, color: 'var(--c-text-muted)', marginTop: 6 }}>
            Generated objects come from the reference server until the generators move into ct-api. Users get a
            random password in the file. Tag git with the same name.
          </div>
          {create.error && <div style={{ color: '#dc2626', fontSize: 12, marginTop: 6 }}>{String(create.error.message)}</div>}
        </Card>
        <Card>
          <div style={{ fontSize: 14, fontWeight: 600, marginBottom: 8 }}>Targets on the release ladder</div>
          <table style={{ fontSize: 13 }}>
            <tbody>
              {targets.map((t) => (
                <tr key={t.id}>
                  <td style={{ padding: '3px 16px 3px 0', fontWeight: 600 }}>{t.name}</td>
                  <td style={{ padding: '3px 16px 3px 0' }}>version <code>{t.schema_version ?? 'none'}</code></td>
                  <td style={{ padding: '3px 16px 3px 0' }}>release {releaseOf(t.schema_version)}</td>
                  <td style={{ padding: '3px 0', color: t.pending.length ? '#ca8a04' : 'var(--c-text-muted)' }}>
                    {t.has_ledger ? `${t.pending.length} pending` : 'not initialised'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
        <DataTable columns={columns} data={releases} loading={isLoading} keyExtractor={(r) => r.tag}
                   emptyTitle="No releases yet" emptyDescription="Make one once the migrations you want are applied." />
      </div>
    </div>
  );
}
