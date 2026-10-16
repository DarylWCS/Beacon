import { useNavigate } from 'react-router-dom';
import { ArrowLeft, Plus } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { DataTable } from '../../components/common/DataTable';
import type { Column } from '../../components/common/DataTable';
import { useBudgetActivities } from '../../hooks/useBudgets';
import type { BudgetActivity } from '../../types/budget';

const muted = <span style={{ color: 'var(--c-text-label)' }}>--</span>;

export function ActivityListPage() {
  const navigate = useNavigate();
  const { data = [], isLoading } = useBudgetActivities();

  const columns: Column<BudgetActivity>[] = [
    {
      key: 'name',
      header: 'Activity',
      render: (a) => (
        <span style={{ display: 'flex', flexDirection: 'column' }}>
          <span style={{ fontWeight: 600, color: 'var(--c-text)' }}>{a.display_name}</span>
          <span style={{ fontFamily: 'monospace', fontSize: 11, color: 'var(--c-text-muted)' }}>{a.code}</span>
        </span>
      ),
    },
    { key: 'unit', header: 'Unit', render: (a) => <span style={{ color: 'var(--c-text)' }}>{a.unit}</span> },
    {
      key: 'compare',
      header: 'Compared with',
      render: (a) => a.compare_measure_id
        ? <span style={{ fontFamily: 'monospace', fontSize: 12, color: 'var(--c-text-secondary)' }}>{a.compare_measure_id}</span>
        : muted,
    },
    { key: 'desc', header: 'Description', render: (a) => <span style={{ color: 'var(--c-text-muted)', fontSize: 12 }}>{a.description ?? ''}</span> },
  ];

  return (
    <div>
      <PageHeader
        title="Budget activities"
        description="What can be budgeted. A budget must name one of these."
        actions={
          <>
            <Button variant="ghost" onClick={() => navigate('/budgets')}>
              <ArrowLeft style={{ width: 15, height: 15 }} />
              Budgets
            </Button>
            <Button onClick={() => navigate('/budgets/activities/new')}>
              <Plus style={{ width: 15, height: 15 }} />
              New Activity
            </Button>
          </>
        }
      />
      <DataTable
        columns={columns}
        data={data}
        keyExtractor={(a) => a.code}
        onRowClick={(a) => navigate(`/budgets/activities/${a.code}`)}
        loading={isLoading}
        emptyTitle="No activities"
        emptyDescription="Add an activity before keying in budgets."
      />
    </div>
  );
}
