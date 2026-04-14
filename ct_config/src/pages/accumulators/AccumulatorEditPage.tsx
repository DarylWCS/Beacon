import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, Copy, Trash2 } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { LoadingSpinner } from '../../components/common/LoadingSpinner';
import { ConfirmDialog } from '../../components/common/ConfirmDialog';
import { AccumulatorForm } from '../../components/accumulators/AccumulatorForm';
import { useAccumulator, useUpdateAccumulator, useDeleteAccumulator } from '../../hooks/useAccumulators';
import { useNotificationStore } from '../../store/notifications';
import type { AccumulatorFormValues } from '../../lib/schemas/accumulator';

export function AccumulatorEditPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const addNotification = useNotificationStore((s) => s.addNotification);

  const { data: accumulator, isLoading } = useAccumulator(id);
  const updateMutation = useUpdateAccumulator();
  const deleteMutation = useDeleteAccumulator();
  const [showDeleteDialog, setShowDeleteDialog] = useState(false);

  async function handleSubmit(data: AccumulatorFormValues) {
    if (!id) return;
    try {
      await updateMutation.mutateAsync({
        id,
        data: {
          display_name: data.display_name,
          type: data.type,
          event_sources: data.event_sources || [],
          filter: data.filter || undefined,
          group_by: data.group_by?.filter(Boolean),
        },
      });
      addNotification({ type: 'success', message: `Accumulator "${id}" updated.` });
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to update accumulator.' });
    }
  }

  async function handleDelete() {
    if (!id) return;
    try {
      await deleteMutation.mutateAsync(id);
      addNotification({ type: 'success', message: 'Accumulator deleted.' });
      navigate('/accumulators');
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to delete accumulator.' });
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

  if (!accumulator) {
    return (
      <div className="text-center" style={{ padding: '64px 0' }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)' }}>Accumulator not found</h2>
        <div style={{ marginTop: 16 }}>
          <Button variant="secondary" onClick={() => navigate('/accumulators')}>Back to Accumulators</Button>
        </div>
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title={`Edit: ${accumulator.display_name}`}
        actions={
          <div className="flex items-center" style={{ gap: 8 }}>
            <Button variant="ghost" onClick={() => navigate('/accumulators')}>
              <ArrowLeft style={{ width: 15, height: 15 }} />
              Back
            </Button>
            <Button variant="secondary" onClick={() => navigate('/accumulators/new', { state: { copyFrom: accumulator } })}>
              <Copy style={{ width: 15, height: 15 }} />
              Copy
            </Button>
            <Button variant="danger" onClick={() => setShowDeleteDialog(true)}>
              <Trash2 style={{ width: 15, height: 15 }} />
              Delete
            </Button>
          </div>
        }
      />
      <div style={{ maxWidth: 800, margin: '0 auto' }}>
        <AccumulatorForm key={accumulator.id} defaultValues={accumulator} isEditing onSubmit={handleSubmit} loading={updateMutation.isPending} />
      </div>
      <ConfirmDialog
        open={showDeleteDialog}
        onClose={() => setShowDeleteDialog(false)}
        onConfirm={handleDelete}
        title="Delete Accumulator"
        message={`Are you sure you want to delete "${accumulator.id}"? Metrics that depend on it may break.`}
        confirmLabel="Delete"
        variant="danger"
        loading={deleteMutation.isPending}
      />
    </div>
  );
}
