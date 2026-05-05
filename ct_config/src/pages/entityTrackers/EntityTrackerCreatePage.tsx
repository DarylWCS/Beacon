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
        key_fields: (data.key_fields || []).map((s) => s.trim()).filter(Boolean),
        key_separator: data.key_separator || ':',
        group_by: (data.group_by || []).filter(Boolean),
        lifecycle_events: [],
        timing_metrics: [],
        output_event_type: '',
        columns: (data.columns || []).map((c) => ({
          name: c.name,
          type: c.type,
          description: c.description ?? '',
          rules: (c.rules || []).map((r) => ({
            event_type: r.event_type,
            op: r.op,
            source: {
              kind: r.source.kind,
              field: r.source.field ?? null,
              value: r.source.value ?? null,
            },
          })),
        })),
        active: data.active,
        description: data.description || '',
      });
      addNotification({ type: 'success', message: `Entity "${data.name}" created.` });
      navigate('/entity-trackers');
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to create tracker.' });
    }
  }

  return (
    <div>
      <PageHeader
        title="Create Entity"
        actions={
          <Button variant="ghost" onClick={() => navigate('/entity-trackers')}>
            <ArrowLeft style={{ width: 15, height: 15 }} />
            Back to Entities
          </Button>
        }
      />
      <div style={{ maxWidth: 900, margin: '0 auto' }}>
        <EntityTrackerForm onSubmit={handleSubmit} loading={createMutation.isPending} />
      </div>
    </div>
  );
}
