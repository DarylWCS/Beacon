import { useNavigate } from 'react-router-dom';
import { Plus } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { Badge } from '../../components/common/Badge';
import { DataTable } from '../../components/common/DataTable';
import type { Column } from '../../components/common/DataTable';
import { useBatchFeeds } from '../../hooks/useBatchFeeds';
import type { BatchFeed } from '../../types/batchFeed';

export function BatchFeedListPage() {
  const navigate = useNavigate();
  const { data, isLoading } = useBatchFeeds();
  const feeds = data?.data ?? [];

  const columns: Column<BatchFeed>[] = [
    {
      key: 'name',
      header: 'Name',
      render: (f) => <span style={{ fontWeight: 600, color: 'var(--c-text)' }}>{f.name}</span>,
    },
    {
      key: 'source',
      header: 'Source',
      render: (f) => (
        <span style={{ fontFamily: 'monospace', fontSize: 12, color: 'var(--c-text-secondary)' }}>
          {f.source_type}: {(f.source_config?.schema as string) ?? ''}.{(f.source_config?.table as string) ?? ''}
        </span>
      ),
    },
    {
      key: 'target',
      header: 'Target',
      render: (f) => (
        <span style={{ fontFamily: 'monospace', fontSize: 12, color: 'var(--c-text-secondary)' }}>
          {f.target_type}: {f.target_schema}.{f.target_table}
        </span>
      ),
    },
    {
      key: 'mode',
      header: 'Mode',
      render: (f) => <Badge variant={f.load_mode === 'incremental' ? 'info' : 'default'}>{f.load_mode}</Badge>,
    },
    {
      key: 'schedule',
      header: 'Schedule',
      render: (f) => (
        <span style={{ fontFamily: 'monospace', fontSize: 12, color: 'var(--c-text-muted)' }}>{f.schedule_cron ?? 'continuous (cdc)'}</span>
      ),
    },
    {
      key: 'columns',
      header: 'Columns',
      render: (f) => (
        <span style={{ fontSize: 12, color: 'var(--c-text-muted)' }}>{f.columns.length} mapped</span>
      ),
    },
    {
      key: 'enabled',
      header: 'Status',
      render: (f) => (
        <Badge variant={f.enabled ? 'success' : 'default'}>{f.enabled ? 'Enabled' : 'Disabled'}</Badge>
      ),
    },
  ];

  return (
    <div>
      <PageHeader
        title="Replication"
        description="Replicated tables kept in step with the source database."
        actions={
          <Button onClick={() => navigate('/batch-feeds/new')}>
            <Plus style={{ width: 15, height: 15 }} />
            Create Replication
          </Button>
        }
      />
      <DataTable
        columns={columns}
        data={feeds}
        keyExtractor={(f) => f.id}
        onRowClick={(f) => navigate(`/batch-feeds/${f.id}`)}
        loading={isLoading}
        emptyTitle="No replications"
        emptyDescription="Create a replication to keep a table from DB2 or another source in step downstream."
        emptyAction={
          <Button onClick={() => navigate('/batch-feeds/new')}>
            <Plus style={{ width: 15, height: 15 }} />
            Create Replication
          </Button>
        }
      />
    </div>
  );
}
