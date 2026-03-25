import { useNavigate } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { EventForm } from '../../components/events/EventForm';
import { useCreateEvent } from '../../hooks/useEvents';
import { useNotificationStore } from '../../store/notifications';
import type { EventTypeFormValues } from '../../lib/schemas/event';

export function EventCreatePage() {
  const navigate = useNavigate();
  const createMutation = useCreateEvent();
  const addNotification = useNotificationStore((s) => s.addNotification);

  async function handleSubmit(data: EventTypeFormValues) {
    try {
      await createMutation.mutateAsync(data);
      addNotification({ type: 'success', message: `Event type "${data.name}" created.` });
      navigate('/events');
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to create event type.' });
    }
  }

  return (
    <div>
      <PageHeader
        title="Create Event Type"
        actions={
          <Button variant="ghost" onClick={() => navigate('/events')}>
            <ArrowLeft style={{ width: 15, height: 15 }} />
            Back to Events
          </Button>
        }
      />
      <div style={{ maxWidth: 800, margin: '0 auto' }}>
        <EventForm onSubmit={handleSubmit} loading={createMutation.isPending} />
      </div>
    </div>
  );
}
