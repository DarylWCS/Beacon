import { useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, Trash2 } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { Input } from '../../components/common/Input';
import { Select } from '../../components/common/Select';
import { TextArea } from '../../components/common/TextArea';
import { FormField } from '../../components/common/FormField';
import { LoadingSpinner } from '../../components/common/LoadingSpinner';
import { ConfirmDialog } from '../../components/common/ConfirmDialog';
import { useBudgetActivity, useDeleteBudgetActivity, useSaveBudgetActivity } from '../../hooks/useBudgets';
import { useAccumulators } from '../../hooks/useAccumulators';
import { useNotificationStore } from '../../store/notifications';
import { messageOf } from '../../api/budgets';
import type { BudgetActivity } from '../../types/budget';

const CODE_RE = /^[a-z][a-z0-9_]{0,39}$/;
const EMPTY: BudgetActivity = { code: '', display_name: '', unit: '', compare_measure_id: null, description: null };

/** Create (route `/budgets/activities/new`) or edit one activity. The code is fixed once saved. */
export function ActivityEditPage() {
  const { code } = useParams<{ code: string }>();
  const isNew = code === 'new';
  const navigate = useNavigate();
  const addNotification = useNotificationStore((s) => s.addNotification);
  const { data: existing, isLoading } = useBudgetActivity(isNew ? undefined : code);
  const { data: measures } = useAccumulators();
  const save = useSaveBudgetActivity();
  const del = useDeleteBudgetActivity();
  const [v, setV] = useState<BudgetActivity>(EMPTY);
  const [confirm, setConfirm] = useState(false);
  const [touched, setTouched] = useState(false);

  useEffect(() => { if (existing) setV(existing); }, [existing]);
  const set = (patch: Partial<BudgetActivity>) => setV((cur) => ({ ...cur, ...patch }));

  const errors: Partial<Record<keyof BudgetActivity, string>> = {};
  if (isNew && !CODE_RE.test(v.code)) errors.code = 'lower case letters, digits and _, starting with a letter';
  if (!v.display_name.trim()) errors.display_name = 'required';
  if (!v.unit.trim()) errors.unit = 'required, e.g. shippers or pallets';

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (Object.keys(errors).length) return;
    const data = { ...v, compare_measure_id: v.compare_measure_id || null, description: v.description?.trim() || null };
    try {
      await save.mutateAsync({ code: v.code, data, isNew });
      addNotification({ type: 'success', message: `Activity "${v.code}" saved.` });
      navigate('/budgets/activities');
    } catch (err) {
      addNotification({ type: 'error', message: messageOf(err) });
    }
  }

  async function handleDelete() {
    try {
      await del.mutateAsync(v.code);
      addNotification({ type: 'success', message: `Activity "${v.code}" deleted.` });
      navigate('/budgets/activities');
    } catch (err) {
      addNotification({ type: 'error', message: messageOf(err), duration: 10000 });
    }
    setConfirm(false);
  }

  if (!isNew && isLoading) {
    return <div className="flex items-center justify-center" style={{ padding: '64px 0' }}><LoadingSpinner size="lg" /></div>;
  }
  const show = (k: keyof BudgetActivity) => (touched ? errors[k] : undefined);

  return (
    <div>
      <PageHeader
        title={isNew ? 'New activity' : `Activity: ${v.display_name || code}`}
        actions={
          <div className="flex items-center" style={{ gap: 8 }}>
            <Button variant="ghost" onClick={() => navigate('/budgets/activities')}>
              <ArrowLeft style={{ width: 15, height: 15 }} />
              Back
            </Button>
            {!isNew && (
              <Button variant="danger" onClick={() => setConfirm(true)}>
                <Trash2 style={{ width: 15, height: 15 }} />
                Delete
              </Button>
            )}
          </div>
        }
      />
      <form onSubmit={submit} noValidate style={{ maxWidth: 640, margin: '0 auto', display: 'flex', flexDirection: 'column', gap: 16 }}>
        <Input label="Code" aria-label="Code" value={v.code} disabled={!isNew}
               onChange={(e) => set({ code: e.target.value })} error={show('code')} />
        <Input label="Name" aria-label="Name" value={v.display_name}
               onChange={(e) => set({ display_name: e.target.value })} error={show('display_name')} />
        <Input label="Unit" aria-label="Unit" value={v.unit}
               onChange={(e) => set({ unit: e.target.value })} error={show('unit')} />
        <Select
          label="Compared with (display only)"
          aria-label="Compared with"
          value={v.compare_measure_id ?? ''}
          placeholder="No measure"
          onChange={(e) => set({ compare_measure_id: e.target.value || null })}
          options={(measures?.data ?? []).map((m) => ({ value: m.id, label: `${m.display_name} (${m.id})` }))}
        />
        <FormField label="Description">
          <TextArea aria-label="Description" rows={3} value={v.description ?? ''} onChange={(e) => set({ description: e.target.value })} />
        </FormField>
        <div className="flex justify-end"><Button type="submit" loading={save.isPending}>Save</Button></div>
      </form>
      <ConfirmDialog
        open={confirm}
        onClose={() => setConfirm(false)}
        onConfirm={handleDelete}
        title="Delete activity"
        message={`Delete "${v.code}"? This is refused while any budget uses it.`}
        confirmLabel="Delete"
        variant="danger"
        loading={del.isPending}
      />
    </div>
  );
}
