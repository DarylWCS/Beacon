import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, Trash2 } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { LoadingSpinner } from '../../components/common/LoadingSpinner';
import { ConfirmDialog } from '../../components/common/ConfirmDialog';
import { EntityTrackerForm } from '../../components/entityTrackers/EntityTrackerForm';
import { useEntityTracker, useUpdateEntityTracker, useDeleteEntityTracker } from '../../hooks/useEntityTrackers';
import { useNotificationStore } from '../../store/notifications';
import type { EntityTrackerFormValues } from '../../lib/schemas/entityTracker';

export function EntityTrackerEditPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const addNotification = useNotificationStore((s) => s.addNotification);

  const { data: tracker, isLoading } = useEntityTracker(id);
  const updateMutation = useUpdateEntityTracker();
  const deleteMutation = useDeleteEntityTracker();
  const [showDeleteDialog, setShowDeleteDialog] = useState(false);

  async function handleSubmit(data: EntityTrackerFormValues) {
    if (!id) return;
    try {
      await updateMutation.mutateAsync({
        id,
        data: {
          name: data.name,
          entity_type: data.entity_type,
          key_field: data.key_field,
          group_by: (data.group_by || []).filter(Boolean),
          lifecycle_events: data.lifecycle_events.map((le) => ({
            name: le.name,
            event_type: le.event_type,
            timestamp_field: le.timestamp_field || 'timestamp',
          })),
          timing_metrics: (data.timing_metrics || []).map((tm) => ({
            name: tm.name,
            from_event: tm.from_event,
            to_event: tm.to_event,
            unit: tm.unit || 'hours',
          })),
          output_event_type: data.output_event_type,
          active: data.active,
          description: data.description || '',
        },
      });
      addNotification({ type: 'success', message: `Tracker "${data.name}" updated.` });
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to update tracker.' });
    }
  }

  async function handleDelete() {
    if (!id) return;
    try {
      await deleteMutation.mutateAsync(id);
      addNotification({ type: 'success', message: 'Tracker deleted.' });
      navigate('/entity-trackers');
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to delete tracker.' });
    }
    setShowDeleteDialog(false);
  }

  if (isLoading) {
    return <div className="flex items-center justify-center" style={{ padding: '64px 0' }}><LoadingSpinner size="lg" /></div>;
  }

  if (!tracker) {
    return (
      <div className="text-center" style={{ padding: '64px 0' }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)' }}>Tracker not found</h2>
        <div style={{ marginTop: 16 }}><Button variant="secondary" onClick={() => navigate('/entity-trackers')}>Back to Trackers</Button></div>
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title={`Edit: ${tracker.name}`}
        actions={
          <div className="flex items-center" style={{ gap: 8 }}>
            <Button variant="ghost" onClick={() => navigate('/entity-trackers')}><ArrowLeft style={{ width: 15, height: 15 }} /> Back</Button>
            <Button variant="danger" onClick={() => setShowDeleteDialog(true)}><Trash2 style={{ width: 15, height: 15 }} /> Delete</Button>
          </div>
        }
      />
      <div style={{ maxWidth: 900, margin: '0 auto' }}>
        <EntityTrackerForm key={tracker.id} defaultValues={tracker} isEditing onSubmit={handleSubmit} loading={updateMutation.isPending} />
      </div>
      <ConfirmDialog
        open={showDeleteDialog}
        onClose={() => setShowDeleteDialog(false)}
        onConfirm={handleDelete}
        title="Delete Entity Tracker"
        message={`Are you sure you want to delete "${tracker.name}"? Entity state history will also be deleted.`}
        confirmLabel="Delete"
        variant="danger"
        loading={deleteMutation.isPending}
      />
    </div>
  );
}
