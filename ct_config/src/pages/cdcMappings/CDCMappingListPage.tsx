import { useNavigate } from 'react-router-dom';
import { Plus } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { Badge } from '../../components/common/Badge';
import { DataTable } from '../../components/common/DataTable';
import type { Column } from '../../components/common/DataTable';
import { useCDCMappings } from '../../hooks/useCDCMappings';
import type { CDCMapping } from '../../types/cdcMapping';

export function CDCMappingListPage() {
  const navigate = useNavigate();
  const { data, isLoading } = useCDCMappings();
  const mappings = data?.data ?? [];

  const columns: Column<CDCMapping>[] = [
    {
      key: 'name',
      header: 'Name',
      render: (m) => (
        <span style={{ fontWeight: 600, color: 'var(--c-text)' }}>{m.name}</span>
      ),
    },
    {
      key: 'source',
      header: 'Source',
      render: (m) => (
        <span style={{ fontFamily: 'monospace', fontSize: 12, color: 'var(--c-text-secondary)' }}>
          {m.source_schema}.{m.source_table}
        </span>
      ),
    },
    {
      key: 'event_type',
      header: 'Event Type',
      render: (m) => <Badge variant="info">{m.event_type}</Badge>,
    },
    {
      key: 'operations',
      header: 'Operations',
      render: (m) => (
        <span className="inline-flex" style={{ gap: 4 }}>
          {m.operations.map((op) => (
            <Badge key={op} variant="default">{op}</Badge>
          ))}
        </span>
      ),
    },
    {
      key: 'fields',
      header: 'Fields',
      render: (m) => (
        <span style={{ color: 'var(--c-text-muted)', fontSize: 12 }}>
          {m.field_mappings.length} mappings
        </span>
      ),
    },
    {
      key: 'row_filter',
      header: 'Row Filter',
      render: (m) => (
        <span style={{ color: 'var(--c-text-muted)', fontSize: 12, fontFamily: m.row_filter ? 'monospace' : undefined }}>
          {m.row_filter || '--'}
        </span>
      ),
    },
    {
      key: 'active',
      header: 'Status',
      render: (m) => (
        <Badge variant={m.active ? 'success' : 'default'}>
          {m.active ? 'Active' : 'Inactive'}
        </Badge>
      ),
    },
  ];

  return (
    <div>
      <PageHeader
        title="CDC Mappings"
        description="Map CSnx table changes to Control Tower via Debezium."
        actions={
          <Button onClick={() => navigate('/cdc-mappings/new')}>
            <Plus style={{ width: 15, height: 15 }} />
            Create Mapping
          </Button>
        }
      />
      <DataTable
        columns={columns}
        data={mappings}
        keyExtractor={(m) => m.id}
        onRowClick={(m) => navigate(`/cdc-mappings/${m.id}`)}
        loading={isLoading}
        emptyTitle="No CDC mappings"
        emptyDescription="Create a mapping to connect DB2 table changes to event types."
        emptyAction={
          <Button onClick={() => navigate('/cdc-mappings/new')}>
            <Plus style={{ width: 15, height: 15 }} />
            Create Mapping
          </Button>
        }
      />
    </div>
  );
}
