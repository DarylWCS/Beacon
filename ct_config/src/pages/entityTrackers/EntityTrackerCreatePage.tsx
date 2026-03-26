import { useNavigate } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { EntityTrackerForm } from '../../components/entityTrackers/EntityTrackerForm';
import { useCreateEntityTracker } from '../../hooks/useEntityTrackers';
import { useNotificationStore } from '../../store/notifications';
import type { EntityTrackerFormValues } from '../../lib/schemas/entityTracker';

export function EntityTrackerCreatePage() {
  const navigate = useNavigate();
  const createMutation = useCreateEntityTracker();
  const addNotification = useNotificationStore((s) => s.addNotification);

  async function handleSubmit(data: EntityTrackerFormValues) {
    try {
      await createMutation.mutateAsync({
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
      });
      addNotification({ type: 'success', message: `Tracker "${data.name}" created.` });
      navigate('/entity-trackers');
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to create tracker.' });
    }
  }

  return (
    <div>
      <PageHeader
        title="Create Entity Tracker"
        actions={
          <Button variant="ghost" onClick={() => navigate('/entity-trackers')}>
            <ArrowLeft style={{ width: 15, height: 15 }} />
            Back to Trackers
          </Button>
        }
      />
      <div style={{ maxWidth: 900, margin: '0 auto' }}>
        <EntityTrackerForm onSubmit={handleSubmit} loading={createMutation.isPending} />
      </div>
    </div>
  );
}
