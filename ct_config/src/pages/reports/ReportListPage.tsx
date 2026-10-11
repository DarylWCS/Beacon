import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Plus } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { Badge } from '../../components/common/Badge';
import { Select } from '../../components/common/Select';
import { DataTable } from '../../components/common/DataTable';
import type { Column } from '../../components/common/DataTable';
import { useReports } from '../../hooks/useReports';
import type { Report, ReportVisibility } from '../../types/report';

const VISIBILITY_VARIANT: Record<ReportVisibility, 'purple' | 'info' | 'default'> = {
  system: 'purple',
  shared: 'info',
  private: 'default',
};

const muted = <span style={{ color: 'var(--c-text-label)' }}>--</span>;

export function ReportListPage() {
  const navigate = useNavigate();
  const { data, isLoading } = useReports();
  const [category, setCategory] = useState('');

  const reports = useMemo(() => data?.data ?? [], [data]);
  const categories = useMemo(() => [...new Set(reports.map((r) => r.category))].sort(), [reports]);
  // Grouped by category, then by name.
  const shown = useMemo(
    () => reports
      .filter((r) => !category || r.category === category)
      .sort((a, b) => a.category.localeCompare(b.category) || a.name.localeCompare(b.name)),
    [reports, category],
  );

  const columns: Column<Report>[] = [
    {
      key: 'name',
      header: 'Name',
      render: (r) => (
        <span style={{ display: 'flex', flexDirection: 'column' }}>
          <span style={{ fontWeight: 600, color: 'var(--c-text)' }}>{r.name}</span>
          <span style={{ fontFamily: 'monospace', fontSize: 11, color: 'var(--c-text-muted)' }}>{r.id}</span>
        </span>
      ),
    },
    {
      key: 'category',
      header: 'Category',
      render: (r) => <span style={{ color: 'var(--c-text)' }}>{r.category}</span>,
    },
    {
      key: 'visibility',
      header: 'Visibility',
      render: (r) => <Badge variant={VISIBILITY_VARIANT[r.visibility]}>{r.visibility}</Badge>,
    },
    {
      key: 'criteria',
      header: 'Criteria',
      render: (r) => <span style={{ color: 'var(--c-text-secondary)' }}>{r.params.length}</span>,
    },
    {
      key: 'updated',
      header: 'Updated',
      render: (r) => r.updated_at
        ? <span style={{ color: 'var(--c-text-muted)', fontSize: 12 }}>{new Date(r.updated_at).toLocaleString()}</span>
        : muted,
    },
  ];

  return (
    <div>
      <PageHeader
        title="Reports"
        description="Parameterised ClickHouse queries shown as table cards on Beacon boards."
        actions={
          <Button onClick={() => navigate('/reports/new')}>
            <Plus style={{ width: 15, height: 15 }} />
            New Report
          </Button>
        }
      />
      {categories.length > 1 && (
        <div style={{ maxWidth: 240, marginBottom: 12 }}>
          <Select
            aria-label="Category"
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            placeholder="All categories"
            options={categories.map((c) => ({ value: c, label: c }))}
          />
        </div>
      )}
      <DataTable
        columns={columns}
        data={shown}
        keyExtractor={(r) => r.id}
        onRowClick={(r) => navigate(`/reports/${r.id}`)}
        loading={isLoading}
        emptyTitle="No reports"
        emptyDescription="Create a report to show a query as a table card."
        emptyAction={
          <Button onClick={() => navigate('/reports/new')}>
            <Plus style={{ width: 15, height: 15 }} />
            New Report
          </Button>
        }
      />
    </div>
  );
}
