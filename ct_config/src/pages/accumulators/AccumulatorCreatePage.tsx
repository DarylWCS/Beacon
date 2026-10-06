import { useLocation, useNavigate } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import type { Accumulator } from '../../types/accumulator';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { AccumulatorForm } from '../../components/accumulators/AccumulatorForm';
import { useCreateAccumulator } from '../../hooks/useAccumulators';
import { useNotificationStore } from '../../store/notifications';
import { toPayload, type AccumulatorFormValues } from '../../lib/schemas/accumulator';

export function AccumulatorCreatePage() {
  const navigate = useNavigate();
  const location = useLocation();
  const copyFrom = (location.state as { copyFrom?: Accumulator } | null)?.copyFrom;
  const createMutation = useCreateAccumulator();
  const addNotification = useNotificationStore((s) => s.addNotification);

  async function handleSubmit(data: AccumulatorFormValues) {
    try {
      const saved = await createMutation.mutateAsync(toPayload(data));
      if (saved.build_status === 'live') {
        addNotification({ type: 'success', message: `Measure "${saved.id}" is live as ${saved.view_name}.` });
      } else {
        addNotification({ type: 'warning', message: `Measure "${saved.id}" was saved, but its view did not build: ${saved.build_error}` });
      }
      navigate(`/accumulators/${saved.id}`);
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Could not create the measure.' });
    }
  }

  return (
    <div>
      <PageHeader
        title="Create Measure"
        actions={
          <Button variant="ghost" onClick={() => navigate('/accumulators')}>
            <ArrowLeft style={{ width: 15, height: 15 }} />
            Back to Measures
          </Button>
        }
      />
      <div style={{ maxWidth: 800, margin: '0 auto' }}>
        <AccumulatorForm copyFrom={copyFrom} onSubmit={handleSubmit} loading={createMutation.isPending} />
      </div>
    </div>
  );
}
