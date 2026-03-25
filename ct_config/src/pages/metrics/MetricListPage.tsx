import { useNavigate } from 'react-router-dom';
import { Plus } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { Badge } from '../../components/common/Badge';
import { DataTable } from '../../components/common/DataTable';
import type { Column } from '../../components/common/DataTable';
import { useMetrics } from '../../hooks/useMetrics';
import { useTags } from '../../hooks/useTags';
import { TAG_COLORS } from '../../lib/constants';
import type { Metric } from '../../types/metric';

export function MetricListPage() {
  const navigate = useNavigate();
  const { data, isLoading } = useMetrics();
  const { data: tagData } = useTags();
  const metrics = data?.data ?? [];
  const tags = tagData?.data ?? [];

  const tagMap = new Map(tags.map((t) => [t.id, t]));

  const columns: Column<Metric>[] = [
    {
      key: 'id',
      header: 'ID',
      render: (m) => (
        <span style={{ fontWeight: 600, fontFamily: 'monospace', fontSize: 12, color: 'var(--c-text)' }}>{m.id}</span>
      ),
    },
    {
      key: 'display_name',
      header: 'Name',
      render: (m) => <span style={{ color: 'var(--c-text)' }}>{m.display_name}</span>,
    },
    {
      key: 'formula',
      header: 'Formula',
      render: (m) => (
        <span style={{ color: 'var(--c-text-muted)', fontFamily: 'monospace', fontSize: 11, maxWidth: 200, overflow: 'hidden', textOverflow: 'ellipsis', display: 'inline-block' }}>
          {m.formula}
        </span>
      ),
    },
    {
      key: 'unit',
      header: 'Unit',
      render: (m) => m.unit ? <Badge>{m.unit}</Badge> : <span style={{ color: 'var(--c-text-label)' }}>--</span>,
    },
    {
      key: 'tags',
      header: 'Tags',
      render: (m) => (
        <span className="inline-flex" style={{ gap: 4 }}>
          {m.tags.map((tagId) => {
            const tag = tagMap.get(tagId);
            if (!tag) return null;
            const colors = TAG_COLORS[tag.color];
            return (
              <span
                key={tagId}
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 4,
                  borderRadius: 9999,
                  padding: '2px 8px',
                  fontSize: 11,
                  fontWeight: 500,
                  background: colors?.bg || 'var(--c-bg-subtle)',
                  color: colors?.text || 'var(--c-text-secondary)',
                }}
              >
                <span style={{ width: 5, height: 5, borderRadius: '50%', background: colors?.dot || '#999' }} />
                {tag.name}
              </span>
            );
          })}
          {m.tags.length === 0 && <span style={{ color: 'var(--c-text-label)' }}>--</span>}
        </span>
      ),
    },
    {
      key: 'thresholds',
      header: 'Thresholds',
      render: (m) => {
        if (!m.thresholds) return <span style={{ color: 'var(--c-text-label)' }}>--</span>;
        return (
          <span className="inline-flex items-center" style={{ gap: 4 }}>
            <span style={{ width: 8, height: 8, borderRadius: '50%', background: '#ef4444' }} title={`Red: ${m.thresholds.red}`} />
            <span style={{ width: 8, height: 8, borderRadius: '50%', background: '#eab308' }} title={`Amber: ${m.thresholds.amber}`} />
            <span style={{ width: 8, height: 8, borderRadius: '50%', background: '#10b981' }} title={`Green: ${m.thresholds.green}`} />
          </span>
        );
      },
    },
  ];

  return (
    <div>
      <PageHeader
        title="Metrics"
        description="KPI formulae computed over accumulators."
        actions={
          <Button onClick={() => navigate('/metrics/new')}>
            <Plus style={{ width: 15, height: 15 }} />
            Create Metric
          </Button>
        }
      />
      <DataTable
        columns={columns}
        data={metrics}
        keyExtractor={(m) => m.id}
        onRowClick={(m) => navigate(`/metrics/${m.id}`)}
        loading={isLoading}
        emptyTitle="No metrics"
        emptyDescription="Create your first metric to define KPIs."
        emptyAction={
          <Button onClick={() => navigate('/metrics/new')}>
            <Plus style={{ width: 15, height: 15 }} />
            Create Metric
          </Button>
        }
      />
    </div>
  );
}
