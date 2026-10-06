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
  DISTINCT: 'default',
};

const muted = { color: 'var(--c-text-muted)', fontSize: 12 };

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
      key: 'source',
      header: 'Source',
      render: (a) => (
        <span style={{ ...muted, fontFamily: 'monospace' }}>
          {a.source_kind === 'view' ? a.source_view : a.event_sources.map((es) => es.event_type).join(', ') || '--'}
        </span>
      ),
    },
    {
      key: 'mode',
      header: 'Served as',
      render: (a) => (
        <span style={muted}>
          {a.built_mode === 'preagg' ? `Pre-aggregated, ${a.effective_refresh_minutes} min` : a.built_mode === 'view' ? 'View' : '--'}
        </span>
      ),
    },
    {
      key: 'status',
      header: 'Status',
      render: (a) => (
        <span title={a.build_error ?? undefined}>
          <Badge variant={a.build_status === 'live' ? 'success' : a.build_status === 'error' ? 'danger' : 'default'}>
            {a.build_status === 'live' ? 'Live' : a.build_status === 'error' ? 'Error' : 'Draft'}
          </Badge>
        </span>
      ),
    },
    {
      key: 'owner',
      header: 'Owner',
      render: (a) => <span style={muted}>{a.owner || '--'}</span>,
    },
  ];

  return (
    <div>
      <PageHeader
        title="Measures"
        description="One number from one source each. Every measure is a ClickHouse view (kv_<id>) that Beacon and Power BI read."
        actions={
          <Button onClick={() => navigate('/accumulators/new')}>
            <Plus style={{ width: 15, height: 15 }} />
            Create Measure
          </Button>
        }
      />
      <DataTable
        columns={columns}
        data={accumulators}
        keyExtractor={(a) => a.id}
        onRowClick={(a) => navigate(`/accumulators/${a.id}`)}
        loading={isLoading}
        emptyTitle="No measures"
        emptyDescription="Create a measure from a replica view or an event type."
        emptyAction={
          <Button onClick={() => navigate('/accumulators/new')}>
            <Plus style={{ width: 15, height: 15 }} />
            Create Measure
          </Button>
        }
      />
    </div>
  );
}
