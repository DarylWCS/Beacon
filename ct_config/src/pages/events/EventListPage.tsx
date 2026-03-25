import { useNavigate } from 'react-router-dom';
import { Plus } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { Badge } from '../../components/common/Badge';
import { DataTable } from '../../components/common/DataTable';
import type { Column } from '../../components/common/DataTable';
import { useEvents } from '../../hooks/useEvents';
import type { EventType } from '../../types/event';

export function EventListPage() {
  const navigate = useNavigate();
  const { data, isLoading } = useEvents();
  const events = data?.data ?? [];

  const columns: Column<EventType>[] = [
    {
      key: 'name',
      header: 'Name',
      render: (e) => (
        <span style={{ fontWeight: 600, color: 'var(--c-text)' }}>{e.name}</span>
      ),
    },
    {
      key: 'description',
      header: 'Description',
      render: (e) => (
        <span style={{ color: 'var(--c-text-muted)', maxWidth: 300, overflow: 'hidden', textOverflow: 'ellipsis' }}>
          {e.description || '--'}
        </span>
      ),
    },
    {
      key: 'fields',
      header: 'Fields',
      render: (e) => <Badge variant="info">{e.fields.length} fields</Badge>,
    },
    {
      key: 'created_at',
      header: 'Created',
      render: (e) => (
        <span style={{ color: 'var(--c-text-muted)' }}>
          {new Date(e.created_at).toLocaleDateString()}
        </span>
      ),
    },
  ];

  return (
    <div>
      <PageHeader
        title="Event Types"
        description="Define the event types processed by the pipeline."
        actions={
          <Button onClick={() => navigate('/events/new')}>
            <Plus style={{ width: 15, height: 15 }} />
            Create Event Type
          </Button>
        }
      />
      <DataTable
        columns={columns}
        data={events}
        keyExtractor={(e) => e.id}
        onRowClick={(e) => navigate(`/events/${e.id}`)}
        loading={isLoading}
        emptyTitle="No event types"
        emptyDescription="Define your first event type to get started."
        emptyAction={
          <Button onClick={() => navigate('/events/new')}>
            <Plus style={{ width: 15, height: 15 }} />
            Create Event Type
          </Button>
        }
      />
    </div>
  );
}
