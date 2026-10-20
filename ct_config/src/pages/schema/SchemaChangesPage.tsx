import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { DataTable, type Column } from '../../components/common/DataTable';
import { schemaApi } from '../../api/schema';
import { useSchemaChanges, useSchemaMigrations, useSchemaMutation } from '../../hooks/useSchema';
import type { SchemaChange } from '../../types/schema';
import { Card, ChangeStatusBadge, SchemaTabs, WhoBar, when } from './common';

export function SchemaChangesPage() {
  const navigate = useNavigate();
  const { data: changes = [], isLoading } = useSchemaChanges();
  const { data: migrations = [] } = useSchemaMigrations();
  const create = useSchemaMutation((title: string) => schemaApi.createChange(title));
  const [title, setTitle] = useState('');
  const outside = migrations.filter((m) => !m.change_id && m.version !== '20261019000000');

  const columns: Column<SchemaChange>[] = [
    { key: 'title', header: 'Change', render: (c) => <span style={{ fontWeight: 600 }}>{c.title}</span> },
    { key: 'status', header: 'Status', render: (c) => <ChangeStatusBadge status={c.status} /> },
    { key: 'version', header: 'Migration', render: (c) => <span className="font-mono text-xs">{c.migration_version ?? '—'}</span> },
    { key: 'objects', header: 'Objects', render: (c) => c.objects.length },
    {
      key: 'targets', header: 'Applied on', render: (c) =>
        (c.targets ?? []).filter((t) => t.applied).map((t) => t.target).join(', ') || '—',
    },
    { key: 'by', header: 'Written by', render: (c) => c.created_by ?? '' },
    { key: 'when', header: 'Created', render: (c) => when(c.created_at) },
  ];

  return (
    <div className="p-6">
      <PageHeader title="Schema" description="Changes to the ClickHouse design: each one becomes a Houseplant migration, applied one target at a time." />
      <SchemaTabs />
      <WhoBar />
      <div style={{ display: 'grid', gap: 16 }}>
        <Card>
          <div className="flex items-center gap-2 text-sm">
            <input className="border rounded px-2 py-1" style={{ width: 360 }} placeholder="What the change does"
                   value={title} onChange={(e) => setTitle(e.target.value)} />
            <Button size="sm" disabled={!title.trim()} loading={create.isPending}
                    onClick={() => create.mutate(title.trim(), { onSuccess: (c) => navigate(`/schema/changes/${c.id}`) })}>
              New change
            </Button>
          </div>
          {create.error && <div style={{ color: '#dc2626', fontSize: 12, marginTop: 6 }}>{String(create.error.message)}</div>}
        </Card>
        <DataTable columns={columns} data={changes} loading={isLoading} keyExtractor={(c) => c.id}
                   onRowClick={(c) => navigate(`/schema/changes/${c.id}`)}
                   emptyTitle="No changes yet" emptyDescription="Start one above." />
        {outside.length > 0 && (
          <Card>
            <div style={{ fontSize: 13 }}>
              Migration files with no change in the tool (written by hand, or from another database):{' '}
              {outside.map((m) => <code key={m.version} className="text-xs" style={{ marginRight: 8 }}>{m.file}</code>)}
            </div>
          </Card>
        )}
      </div>
    </div>
  );
}
