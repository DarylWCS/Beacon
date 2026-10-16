import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Plus, RefreshCw, Trash2, Upload, ListChecks } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { Badge } from '../../components/common/Badge';
import { Select } from '../../components/common/Select';
import { Input } from '../../components/common/Input';
import { DataTable } from '../../components/common/DataTable';
import type { Column } from '../../components/common/DataTable';
import { ConfirmDialog } from '../../components/common/ConfirmDialog';
import {
  useBudgetActivities, useBudgets, useDeleteBudget, useResyncBudgets, useUnsyncedBudgets,
} from '../../hooks/useBudgets';
import { useNotificationStore } from '../../store/notifications';
import { PERIOD_TYPES } from '../../lib/budgetPeriods';
import type { Budget, BudgetFilters } from '../../types/budget';

const muted = <span style={{ color: 'var(--c-text-label)' }}>--</span>;

function fmtValue(v: string, maxDigits = 4) {
  const n = Number(v);
  return Number.isFinite(n) ? n.toLocaleString(undefined, { maximumFractionDigits: maxDigits }) : v;
}

export function BudgetListPage() {
  const navigate = useNavigate();
  const addNotification = useNotificationStore((s) => s.addNotification);
  const [filters, setFilters] = useState<BudgetFilters>({});
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirm, setConfirm] = useState(false);

  const { data: budgets = [], isLoading } = useBudgets(filters);
  const { data: unsynced = [] } = useUnsyncedBudgets();
  const { data: activities = [] } = useBudgetActivities();
  const resync = useResyncBudgets();
  const del = useDeleteBudget();

  const units = useMemo(() => Object.fromEntries(activities.map((a) => [a.code, a.unit])), [activities]);
  const names = useMemo(() => Object.fromEntries(activities.map((a) => [a.code, a.display_name])), [activities]);
  const warehouses = useMemo(() => [...new Set(budgets.map((b) => b.warehouse_code))].sort(), [budgets]);
  const set = (patch: BudgetFilters) => setFilters((f) => ({ ...f, ...patch }));

  function toggle(id: string) {
    setSelected((cur) => {
      const next = new Set(cur);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
  }

  async function handleResync() {
    try {
      const r = await resync.mutateAsync();
      addNotification(r.error
        ? { type: 'error', message: `Resync failed: ${r.error}`, duration: 10000 }
        : { type: 'success', message: `${r.pushed} budget(s) sent to ClickHouse.` });
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Resync failed.' });
    }
  }

  async function handleDelete() {
    const ids = [...selected];
    let failed = 0;
    for (const id of ids) {
      try { await del.mutateAsync(id); } catch { failed += 1; }
    }
    setSelected(new Set());
    setConfirm(false);
    addNotification(failed
      ? { type: 'error', message: `${failed} of ${ids.length} budget(s) could not be deleted.` }
      : { type: 'success', message: `${ids.length} budget(s) deleted.` });
  }

  const columns: Column<Budget>[] = [
    {
      key: 'select',
      header: '',
      render: (b) => (
        <input
          type="checkbox"
          aria-label={`Select ${b.warehouse_code} ${b.activity_code} ${b.period_label}`}
          checked={selected.has(b.id)}
          onClick={(e) => e.stopPropagation()}
          onChange={() => toggle(b.id)}
        />
      ),
    },
    {
      key: 'warehouse',
      header: 'Warehouse',
      render: (b) => (
        <span style={{ color: 'var(--c-text)' }}>
          {b.warehouse_code}
          <span style={{ color: 'var(--c-text-muted)', fontSize: 11 }}> · {b.company_code} / {b.facility_code}</span>
        </span>
      ),
    },
    {
      key: 'section',
      header: 'Section',
      render: (b) => b.section_code
        ? <span style={{ color: 'var(--c-text)' }}>{b.section_code}</span>
        : <span style={{ color: 'var(--c-text-muted)' }}>whole warehouse</span>,
    },
    { key: 'activity', header: 'Activity', render: (b) => <span style={{ color: 'var(--c-text)' }}>{names[b.activity_code] ?? b.activity_code}</span> },
    { key: 'period', header: 'Period', render: (b) => <span style={{ color: 'var(--c-text)' }}>{b.period_label}</span> },
    {
      key: 'value',
      header: 'Budget',
      render: (b) => (
        <span style={{ color: 'var(--c-text)', fontVariantNumeric: 'tabular-nums' }}>
          {fmtValue(b.budget_value)} <span style={{ color: 'var(--c-text-muted)', fontSize: 11 }}>{units[b.activity_code] ?? ''}</span>
        </span>
      ),
    },
    {
      key: 'daily',
      header: 'Per day',
      render: (b) => b.period_type === 'day' ? muted
        : <span style={{ color: 'var(--c-text-secondary)', fontVariantNumeric: 'tabular-nums' }}>{fmtValue(b.daily_value, 1)}</span>,
    },
    { key: 'source', header: 'Source', render: (b) => <Badge variant={b.source === 'upload' ? 'info' : 'default'}>{b.source}</Badge> },
    {
      key: 'updated',
      header: 'Updated',
      render: (b) => (
        <span style={{ color: 'var(--c-text-muted)', fontSize: 12 }}>
          {b.updated_by ?? ''}{b.updated_at ? ` · ${new Date(b.updated_at).toLocaleDateString()}` : ''}
        </span>
      ),
    },
    {
      key: 'sync',
      header: 'ClickHouse',
      render: (b) => b.synced_at ? <Badge variant="success">synced</Badge> : <Badge variant="warning">pending</Badge>,
    },
  ];

  return (
    <div>
      <PageHeader
        title="Budgets"
        description="Budgets and capacities, spread to days in ct_reporting.dv_budget so they compare with actuals as measures."
        actions={
          <>
            <Button variant="ghost" onClick={() => navigate('/budgets/activities')}>
              <ListChecks style={{ width: 15, height: 15 }} />
              Activities
            </Button>
            <Button variant="secondary" onClick={() => navigate('/budgets/upload')}>
              <Upload style={{ width: 15, height: 15 }} />
              Upload CSV
            </Button>
            <Button onClick={() => navigate('/budgets/new')}>
              <Plus style={{ width: 15, height: 15 }} />
              New Budget
            </Button>
          </>
        }
      />

      {unsynced.length > 0 && (
        <div
          role="status"
          className="flex items-center justify-between"
          style={{ marginBottom: 12, padding: '10px 14px', borderRadius: 10, background: '#fefce8', border: '1px solid #fde68a' }}
        >
          <span style={{ fontSize: 13, color: '#854d0e' }}>
            {unsynced.length} budget change(s) are saved but not yet in ClickHouse, so cards do not show them.
          </span>
          <Button size="sm" variant="secondary" onClick={handleResync} loading={resync.isPending}>
            <RefreshCw style={{ width: 14, height: 14 }} />
            Resync
          </Button>
        </div>
      )}

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: 10, marginBottom: 12 }}>
        <Select aria-label="Activity filter" value={filters.activity_code ?? ''} placeholder="All activities"
                onChange={(e) => set({ activity_code: e.target.value || undefined })}
                options={activities.map((a) => ({ value: a.code, label: a.display_name }))} />
        <Select aria-label="Warehouse filter" value={filters.warehouse_code ?? ''} placeholder="All warehouses"
                onChange={(e) => set({ warehouse_code: e.target.value || undefined })}
                options={warehouses.map((w) => ({ value: w, label: `Warehouse ${w}` }))} />
        <Select aria-label="Period type filter" value={filters.period_type ?? ''} placeholder="All period types"
                onChange={(e) => set({ period_type: e.target.value || undefined })}
                options={PERIOD_TYPES} />
        <Input aria-label="From" type="date" value={filters.from ?? ''} onChange={(e) => set({ from: e.target.value || undefined })} />
        <Input aria-label="To" type="date" value={filters.to ?? ''} onChange={(e) => set({ to: e.target.value || undefined })} />
      </div>

      {selected.size > 0 && (
        <div className="flex items-center" style={{ gap: 8, marginBottom: 12 }}>
          <span style={{ fontSize: 13, color: 'var(--c-text-secondary)' }}>{selected.size} selected</span>
          <Button size="sm" variant="danger" onClick={() => setConfirm(true)}>
            <Trash2 style={{ width: 14, height: 14 }} />
            Delete
          </Button>
        </div>
      )}

      <DataTable
        columns={columns}
        data={budgets}
        keyExtractor={(b) => b.id}
        onRowClick={(b) => navigate(`/budgets/${b.id}`)}
        loading={isLoading}
        emptyTitle="No budgets"
        emptyDescription="Key in a budget, or upload a month of them as a CSV."
        emptyAction={<Button onClick={() => navigate('/budgets/new')}><Plus style={{ width: 15, height: 15 }} />New Budget</Button>}
      />

      <ConfirmDialog
        open={confirm}
        onClose={() => setConfirm(false)}
        onConfirm={handleDelete}
        title="Delete budgets"
        message={`Delete ${selected.size} budget(s)? Cards stop counting them once ClickHouse has the delete.`}
        confirmLabel="Delete"
        variant="danger"
        loading={del.isPending}
      />
    </div>
  );
}
