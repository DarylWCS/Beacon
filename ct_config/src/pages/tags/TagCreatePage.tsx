import { useNavigate } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { TagForm } from '../../components/tags/TagForm';
import { useCreateTag } from '../../hooks/useTags';
import { useNotificationStore } from '../../store/notifications';
import type { TagFormValues } from '../../lib/schemas/tag';

export function TagCreatePage() {
  const navigate = useNavigate();
  const createMutation = useCreateTag();
  const addNotification = useNotificationStore((s) => s.addNotification);

  async function handleSubmit(data: TagFormValues) {
    try {
      await createMutation.mutateAsync(data);
      addNotification({ type: 'success', message: `Tag "${data.name}" created.` });
      navigate('/tags');
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to create tag.' });
    }
  }

  return (
    <div>
      <PageHeader
        title="Create Tag"
        actions={
          <Button variant="ghost" onClick={() => navigate('/tags')}>
            <ArrowLeft style={{ width: 15, height: 15 }} />
            Back to Tags
          </Button>
        }
      />
      <div style={{ maxWidth: 600, margin: '0 auto' }}>
        <TagForm onSubmit={handleSubmit} loading={createMutation.isPending} />
      </div>
    </div>
  );
}
