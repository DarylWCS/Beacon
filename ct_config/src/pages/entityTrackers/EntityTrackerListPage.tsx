import { useNavigate } from 'react-router-dom';
import { Plus } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { Badge } from '../../components/common/Badge';
import { DataTable } from '../../components/common/DataTable';
import type { Column } from '../../components/common/DataTable';
import { useEntityTrackers } from '../../hooks/useEntityTrackers';
import type { EntityTracker } from '../../types/entityTracker';

export function EntityTrackerListPage() {
  const navigate = useNavigate();
  const { data, isLoading } = useEntityTrackers();
  const trackers = data?.data ?? [];

  const columns: Column<EntityTracker>[] = [
    {
      key: 'name',
      header: 'Name',
      render: (t) => <span style={{ fontWeight: 600, color: 'var(--c-text)' }}>{t.name}</span>,
    },
    {
      key: 'entity_type',
      header: 'Entity Type',
      render: (t) => <Badge variant="purple">{t.entity_type}</Badge>,
    },
    {
      key: 'key_field',
      header: 'Key Field',
      render: (t) => <span style={{ fontFamily: 'monospace', fontSize: 12, color: 'var(--c-text-secondary)' }}>{t.key_field}</span>,
    },
    {
      key: 'lifecycle',
      header: 'Lifecycle Events',
      render: (t) => (
        <span style={{ color: 'var(--c-text-muted)', fontSize: 12 }}>
          {(t.lifecycle_events?.length ?? 0)} events
        </span>
      ),
    },
    {
      key: 'timing',
      header: 'Timing Metrics',
      render: (t) => (
        <span style={{ color: 'var(--c-text-muted)', fontSize: 12 }}>
          {(t.timing_metrics?.length ?? 0)} metrics
        </span>
      ),
    },
    {
      key: 'active',
      header: 'Status',
      render: (t) => <Badge variant={t.active ? 'success' : 'default'}>{t.active ? 'Active' : 'Inactive'}</Badge>,
    },
  ];

  return (
    <div>
      <PageHeader
        title="Entity Trackers"
        description="Track entities through lifecycle events and compute timing metrics."
        actions={
          <Button onClick={() => navigate('/entity-trackers/new')}>
            <Plus style={{ width: 15, height: 15 }} />
            Create Tracker
          </Button>
        }
      />
      <DataTable
        columns={columns}
        data={trackers}
        keyExtractor={(t) => t.id}
        onRowClick={(t) => navigate(`/entity-trackers/${t.id}`)}
        loading={isLoading}
        emptyTitle="No entity trackers"
        emptyDescription="Create a tracker to measure timing between lifecycle events."
        emptyAction={
          <Button onClick={() => navigate('/entity-trackers/new')}>
            <Plus style={{ width: 15, height: 15 }} />
            Create Tracker
          </Button>
        }
      />
    </div>
  );
}
