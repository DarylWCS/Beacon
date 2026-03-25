import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, Trash2 } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { LoadingSpinner } from '../../components/common/LoadingSpinner';
import { ConfirmDialog } from '../../components/common/ConfirmDialog';
import { TagForm } from '../../components/tags/TagForm';
import { useTag, useUpdateTag, useDeleteTag } from '../../hooks/useTags';
import { useNotificationStore } from '../../store/notifications';
import type { TagFormValues } from '../../lib/schemas/tag';

export function TagEditPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const addNotification = useNotificationStore((s) => s.addNotification);

  const { data: tag, isLoading } = useTag(id);
  const updateMutation = useUpdateTag();
  const deleteMutation = useDeleteTag();
  const [showDeleteDialog, setShowDeleteDialog] = useState(false);

  async function handleSubmit(data: TagFormValues) {
    if (!id) return;
    try {
      await updateMutation.mutateAsync({ id, data });
      addNotification({ type: 'success', message: `Tag "${data.name}" updated.` });
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to update tag.' });
    }
  }

  async function handleDelete() {
    if (!id) return;
    try {
      await deleteMutation.mutateAsync(id);
      addNotification({ type: 'success', message: 'Tag deleted.' });
      navigate('/tags');
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to delete tag.' });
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

  if (!tag) {
    return (
      <div className="text-center" style={{ padding: '64px 0' }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)' }}>Tag not found</h2>
        <div style={{ marginTop: 16 }}>
          <Button variant="secondary" onClick={() => navigate('/tags')}>Back to Tags</Button>
        </div>
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title={`Edit: ${tag.name}`}
        actions={
          <div className="flex items-center" style={{ gap: 8 }}>
            <Button variant="ghost" onClick={() => navigate('/tags')}>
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
      <div style={{ maxWidth: 600, margin: '0 auto' }}>
        <TagForm key={tag.id} defaultValues={tag} isEditing onSubmit={handleSubmit} loading={updateMutation.isPending} />
      </div>
      <ConfirmDialog
        open={showDeleteDialog}
        onClose={() => setShowDeleteDialog(false)}
        onConfirm={handleDelete}
        title="Delete Tag"
        message={`Are you sure you want to delete "${tag.name}"? This action cannot be undone.`}
        confirmLabel="Delete"
        variant="danger"
        loading={deleteMutation.isPending}
      />
    </div>
  );
}
