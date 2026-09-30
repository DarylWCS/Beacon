import { useNavigate } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { BatchFeedForm } from '../../components/batchFeeds/BatchFeedForm';
import { useCreateBatchFeed } from '../../hooks/useBatchFeeds';
import { useNotificationStore } from '../../store/notifications';
import type { BatchFeedFormValues } from '../../lib/schemas/batchFeed';
import { formToCreatePayload } from './toPayload';

export function BatchFeedCreatePage() {
  const navigate = useNavigate();
  const createMutation = useCreateBatchFeed();
  const addNotification = useNotificationStore((s) => s.addNotification);

  async function handleSubmit(data: BatchFeedFormValues) {
    try {
      const created = await createMutation.mutateAsync(formToCreatePayload(data));
      addNotification({ type: 'success', message: `Replication "${data.name}" created.` });
      navigate(`/batch-feeds/${created.id}`);
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to create replication.' });
    }
  }

  return (
    <div>
      <PageHeader
        title="Create Replication"
        actions={
          <Button variant="ghost" onClick={() => navigate('/batch-feeds')}>
            <ArrowLeft style={{ width: 15, height: 15 }} />
            Back to Replication
          </Button>
        }
      />
      <div style={{ maxWidth: 1200, margin: '0 auto' }}>
        <BatchFeedForm onSubmit={handleSubmit} loading={createMutation.isPending} />
      </div>
    </div>
  );
}
