import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { BudgetForm } from '../../components/budgets/BudgetForm';
import { useCreateBudget } from '../../hooks/useBudgets';
import { useNotificationStore } from '../../store/notifications';
import { messageOf, problemsOf } from '../../api/budgets';
import { notifySaved } from '../../lib/budgetNotify';
import type { BudgetCreate, BudgetProblem } from '../../types/budget';

export function BudgetCreatePage() {
  const navigate = useNavigate();
  const addNotification = useNotificationStore((s) => s.addNotification);
  const create = useCreateBudget();
  const [problems, setProblems] = useState<BudgetProblem[]>([]);

  async function handleSubmit(values: BudgetCreate) {
    setProblems([]);
    try {
      const result = await create.mutateAsync(values);
      notifySaved(addNotification, result, 'created');
      navigate('/budgets');
    } catch (err) {
      const p = problemsOf(err);
      if (p.length) setProblems(p);
      else addNotification({ type: 'error', message: messageOf(err) });
    }
  }

  return (
    <div>
      <PageHeader
        title="New Budget"
        description="A day, week or month figure for one warehouse (or one section of it) and one activity."
        actions={
          <Button variant="ghost" onClick={() => navigate('/budgets')}>
            <ArrowLeft style={{ width: 15, height: 15 }} />
            Back
          </Button>
        }
      />
      <div style={{ maxWidth: 900, margin: '0 auto' }}>
        <BudgetForm onSubmit={handleSubmit} loading={create.isPending} problems={problems} />
      </div>
    </div>
  );
}
