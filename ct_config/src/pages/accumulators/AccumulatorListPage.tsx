import { useNavigate } from 'react-router-dom';
import { Plus } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { Badge } from '../../components/common/Badge';
import { DataTable } from '../../components/common/DataTable';
import type { Column } from '../../components/common/DataTable';
import { useAccumulators } from '../../hooks/useAccumulators';
import type { Accumulator } from '../../types/accumulator';

const typeBadgeVariant: Record<string, 'info' | 'purple' | 'success' | 'warning' | 'default'> = {
  COUNT: 'info',
  SUM: 'purple',
  AVG: 'success',
  MIN: 'warning',
  MAX: 'warning',
  LAST: 'default',
  RATE: 'default',
  DISTINCT: 'default',
};

export function AccumulatorListPage() {
  const navigate = useNavigate();
  const { data, isLoading } = useAccumulators();
  const accumulators = data?.data ?? [];

  const columns: Column<Accumulator>[] = [
    {
      key: 'id',
      header: 'ID',
      render: (a) => (
        <span style={{ fontWeight: 600, fontFamily: 'monospace', fontSize: 12, color: 'var(--c-text)' }}>{a.id}</span>
      ),
    },
    {
      key: 'display_name',
      header: 'Name',
      render: (a) => <span style={{ color: 'var(--c-text)' }}>{a.display_name}</span>,
    },
    {
      key: 'type',
      header: 'Type',
      render: (a) => <Badge variant={typeBadgeVariant[a.type] || 'default'}>{a.type}</Badge>,
    },
    {
      key: 'event_sources',
      header: 'Event Sources',
      render: (a) => (
        <span style={{ color: 'var(--c-text-muted)', fontFamily: 'monospace', fontSize: 12 }}>
          {a.event_sources.length > 0
            ? a.event_sources.map((es) => `${es.event_type}:${es.field}`).join(', ')
            : '--'}
        </span>
      ),
    },
    {
      key: 'filter',
      header: 'Filter',
      render: (a) => (
        <span style={{ color: 'var(--c-text-muted)', maxWidth: 200, overflow: 'hidden', textOverflow: 'ellipsis', display: 'inline-block', fontSize: 12 }}>
          {a.filter || '--'}
        </span>
      ),
    },
    {
      key: 'group_by',
      header: 'Group By',
      render: (a) => (
        <span style={{ color: 'var(--c-text-muted)', fontSize: 12 }}>
          {a.group_by.length > 0 ? a.group_by.join(', ') : '--'}
        </span>
      ),
    },
  ];

  return (
    <div>
      <PageHeader
        title="Accumulators"
        description="Building blocks that fold events into running state."
        actions={
          <Button onClick={() => navigate('/accumulators/new')}>
            <Plus style={{ width: 15, height: 15 }} />
            Create Accumulator
          </Button>
        }
      />
      <DataTable
        columns={columns}
        data={accumulators}
        keyExtractor={(a) => a.id}
        onRowClick={(a) => navigate(`/accumulators/${a.id}`)}
        loading={isLoading}
        emptyTitle="No accumulators"
        emptyDescription="Create your first accumulator to start building the pipeline."
        emptyAction={
          <Button onClick={() => navigate('/accumulators/new')}>
            <Plus style={{ width: 15, height: 15 }} />
            Create Accumulator
          </Button>
        }
      />
    </div>
  );
}
