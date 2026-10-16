import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, Trash2 } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { Badge } from '../../components/common/Badge';
import { LoadingSpinner } from '../../components/common/LoadingSpinner';
import { ConfirmDialog } from '../../components/common/ConfirmDialog';
import { BudgetForm } from '../../components/budgets/BudgetForm';
import { useBudget, useDeleteBudget, useUpdateBudget } from '../../hooks/useBudgets';
import { useNotificationStore } from '../../store/notifications';
import { messageOf, problemsOf } from '../../api/budgets';
import { notifySaved } from '../../lib/budgetNotify';
import type { BudgetCreate, BudgetProblem } from '../../types/budget';

export function BudgetEditPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const addNotification = useNotificationStore((s) => s.addNotification);
  const { data: budget, isLoading } = useBudget(id);
  const update = useUpdateBudget();
  const del = useDeleteBudget();
  const [problems, setProblems] = useState<BudgetProblem[]>([]);
  const [confirm, setConfirm] = useState(false);

  async function handleSubmit(values: BudgetCreate) {
    if (!id) return;
    setProblems([]);
    try {
      // Only the value and notes change in place; the server refuses anything else.
      const result = await update.mutateAsync({ id, data: { budget_value: values.budget_value, notes: values.notes } });
      notifySaved(addNotification, result, 'saved');
    } catch (err) {
      const p = problemsOf(err);
      if (p.length) setProblems(p);
      else addNotification({ type: 'error', message: messageOf(err) });
    }
  }

  async function handleDelete() {
    if (!id) return;
    try {
      await del.mutateAsync(id);
      addNotification({ type: 'success', message: 'Budget deleted.' });
      navigate('/budgets');
    } catch (err) {
      addNotification({ type: 'error', message: messageOf(err) });
    }
    setConfirm(false);
  }

  if (isLoading) {
    return <div className="flex items-center justify-center" style={{ padding: '64px 0' }}><LoadingSpinner size="lg" /></div>;
  }
  if (!budget) {
    return (
      <div className="text-center" style={{ padding: '64px 0' }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)' }}>Budget not found</h2>
        <div style={{ marginTop: 16 }}><Button variant="secondary" onClick={() => navigate('/budgets')}>Back to Budgets</Button></div>
      </div>
    );
  }

  const where = budget.section_code ? `section ${budget.section_code}` : 'whole warehouse';
  return (
    <div>
      <PageHeader
        title={`${budget.activity_code} · warehouse ${budget.warehouse_code} · ${budget.period_label}`}
        description={`${where}. To change the warehouse, section, activity or period, delete this budget and create a new one.`}
        actions={
          <div className="flex items-center" style={{ gap: 8 }}>
            {budget.synced_at ? <Badge variant="success">in ClickHouse</Badge> : <Badge variant="warning">not yet in ClickHouse</Badge>}
            <Button variant="ghost" onClick={() => navigate('/budgets')}>
              <ArrowLeft style={{ width: 15, height: 15 }} />
              Back
            </Button>
            <Button variant="danger" onClick={() => setConfirm(true)}>
              <Trash2 style={{ width: 15, height: 15 }} />
              Delete
            </Button>
          </div>
        }
      />
      <div style={{ maxWidth: 900, margin: '0 auto' }}>
        <BudgetForm key={budget.id} existing={budget} onSubmit={handleSubmit} loading={update.isPending} problems={problems} />
      </div>
      <ConfirmDialog
        open={confirm}
        onClose={() => setConfirm(false)}
        onConfirm={handleDelete}
        title="Delete budget"
        message={`Delete the ${budget.period_label} ${budget.activity_code} budget for warehouse ${budget.warehouse_code} (${where})?`}
        confirmLabel="Delete"
        variant="danger"
        loading={del.isPending}
      />
    </div>
  );
}
