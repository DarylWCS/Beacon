import { useNavigate } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { MetricForm } from '../../components/metrics/MetricForm';
import { useCreateMetric } from '../../hooks/useMetrics';
import { useNotificationStore } from '../../store/notifications';
import type { MetricFormValues } from '../../lib/schemas/metric';

export function MetricCreatePage() {
  const navigate = useNavigate();
  const createMutation = useCreateMetric();
  const addNotification = useNotificationStore((s) => s.addNotification);

  async function handleSubmit(data: MetricFormValues) {
    try {
      const hasThresholds = data.thresholds_red || data.thresholds_amber || data.thresholds_green;
      const saved = await createMutation.mutateAsync({
        id: data.id,
        display_name: data.display_name,
        description: data.description || undefined,
        formula: data.formula,
        unit: data.unit || undefined,
        thresholds: hasThresholds
          ? { red: data.thresholds_red || '', amber: data.thresholds_amber || '', green: data.thresholds_green || '' }
          : undefined,
        tags: data.tags,
        benchmarks: data.benchmarks,
        company_thresholds: data.company_thresholds,
        compare_last_year: data.compare_last_year,
        owner: data.owner || null,
        standard_ref: data.standard_ref || null,
      });
      addNotification({ type: 'success', message: `Metric "${data.id}" created.` });
      if (saved.rebuilt_measures?.length) {
        addNotification({ type: 'info', message: `Now pre-aggregated, because this metric uses them: ${saved.rebuilt_measures.join(', ')}.` });
      }
      navigate('/metrics');
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to create metric.' });
    }
  }

  return (
    <div>
      <PageHeader
        title="Create Metric"
        actions={
          <Button variant="ghost" onClick={() => navigate('/metrics')}>
            <ArrowLeft style={{ width: 15, height: 15 }} />
            Back to Metrics
          </Button>
        }
      />
      <div style={{ maxWidth: 800, margin: '0 auto' }}>
        <MetricForm onSubmit={handleSubmit} loading={createMutation.isPending} />
      </div>
    </div>
  );
}
