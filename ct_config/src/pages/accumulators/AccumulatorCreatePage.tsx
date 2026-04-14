import { useNavigate, useLocation } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import type { Accumulator } from '../../types/accumulator';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { AccumulatorForm } from '../../components/accumulators/AccumulatorForm';
import { useCreateAccumulator } from '../../hooks/useAccumulators';
import { useNotificationStore } from '../../store/notifications';
import type { AccumulatorFormValues } from '../../lib/schemas/accumulator';

export function AccumulatorCreatePage() {
  const navigate = useNavigate();
  const location = useLocation();
  const copyFrom = (location.state as { copyFrom?: Accumulator } | null)?.copyFrom;
  const createMutation = useCreateAccumulator();
  const addNotification = useNotificationStore((s) => s.addNotification);

  async function handleSubmit(data: AccumulatorFormValues) {
    try {
      await createMutation.mutateAsync({
        ...data,
        event_sources: data.event_sources || [],
        filter: data.filter || undefined,
        group_by: data.group_by?.filter(Boolean),
      });
      addNotification({ type: 'success', message: `Accumulator "${data.id}" created.` });
      navigate('/accumulators');
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to create accumulator.' });
    }
  }

  return (
    <div>
      <PageHeader
        title="Create Accumulator"
        actions={
          <Button variant="ghost" onClick={() => navigate('/accumulators')}>
            <ArrowLeft style={{ width: 15, height: 15 }} />
            Back to Accumulators
          </Button>
        }
      />
      <div style={{ maxWidth: 800, margin: '0 auto' }}>
        <AccumulatorForm
          defaultValues={copyFrom ? { ...copyFrom, id: '' } : undefined}
          onSubmit={handleSubmit}
          loading={createMutation.isPending}
        />
      </div>
    </div>
  );
}
