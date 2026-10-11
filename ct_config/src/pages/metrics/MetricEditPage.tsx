import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, Trash2 } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { LoadingSpinner } from '../../components/common/LoadingSpinner';
import { ConfirmDialog } from '../../components/common/ConfirmDialog';
import { MetricForm } from '../../components/metrics/MetricForm';
import { useMetric, useUpdateMetric, useDeleteMetric } from '../../hooks/useMetrics';
import { useNotificationStore } from '../../store/notifications';
import type { MetricFormValues } from '../../lib/schemas/metric';

export function MetricEditPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const addNotification = useNotificationStore((s) => s.addNotification);

  const { data: metric, isLoading } = useMetric(id);
  const updateMutation = useUpdateMetric();
  const deleteMutation = useDeleteMetric();
  const [showDeleteDialog, setShowDeleteDialog] = useState(false);

  async function handleSubmit(data: MetricFormValues) {
    if (!id) return;
    try {
      const hasThresholds = data.thresholds_red || data.thresholds_amber || data.thresholds_green;
      const saved = await updateMutation.mutateAsync({
        id,
        data: {
          display_name: data.display_name,
          description: data.description || undefined,
          formula: data.formula,
          unit: data.unit || undefined,
          thresholds: hasThresholds
            ? { red: data.thresholds_red || '', amber: data.thresholds_amber || '', green: data.thresholds_green || '' }
            : null,
          tags: data.tags,
          benchmarks: data.benchmarks,
          company_thresholds: data.company_thresholds,
          compare_last_year: data.compare_last_year,
          owner: data.owner || null,
          standard_ref: data.standard_ref || null,
        },
      });
      addNotification({ type: 'success', message: `Metric "${id}" updated.` });
      if (saved.rebuilt_measures?.length) {
        addNotification({ type: 'info', message: `Pre-aggregation switched for: ${saved.rebuilt_measures.join(', ')}.` });
      }
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to update metric.' });
    }
  }

  async function handleDelete() {
    if (!id) return;
    try {
      await deleteMutation.mutateAsync(id);
      addNotification({ type: 'success', message: 'Metric deleted.' });
      navigate('/metrics');
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to delete metric.' });
    }
    setShowDeleteDialog(false);
  }

  if (isLoading) {
    return (
      <div className="flex items-center justify-center" style={{ padding: '64px 0' }}>
        <LoadingSpinner size="lg" />
      </div>
    );
  }

  if (!metric) {
    return (
      <div className="text-center" style={{ padding: '64px 0' }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)' }}>Metric not found</h2>
        <div style={{ marginTop: 16 }}>
          <Button variant="secondary" onClick={() => navigate('/metrics')}>Back to Metrics</Button>
        </div>
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title={`Edit: ${metric.display_name}`}
        actions={
          <div className="flex items-center" style={{ gap: 8 }}>
            <Button variant="ghost" onClick={() => navigate('/metrics')}>
              <ArrowLeft style={{ width: 15, height: 15 }} />
              Back
            </Button>
            <Button variant="danger" onClick={() => setShowDeleteDialog(true)}>
              <Trash2 style={{ width: 15, height: 15 }} />
              Delete
            </Button>
          </div>
        }
      />
      <div style={{ maxWidth: 800, margin: '0 auto' }}>
        <MetricForm key={metric.id} defaultValues={metric} isEditing onSubmit={handleSubmit} loading={updateMutation.isPending} />
      </div>
      <ConfirmDialog
        open={showDeleteDialog}
        onClose={() => setShowDeleteDialog(false)}
        onConfirm={handleDelete}
        title="Delete Metric"
        message={`Are you sure you want to delete "${metric.id}"? This action cannot be undone.`}
        confirmLabel="Delete"
        variant="danger"
        loading={deleteMutation.isPending}
      />
    </div>
  );
}
