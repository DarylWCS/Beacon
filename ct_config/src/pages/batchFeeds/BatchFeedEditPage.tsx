import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, Play, Square, Trash2 } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { ConfirmDialog } from '../../components/common/ConfirmDialog';
import { BatchFeedForm } from '../../components/batchFeeds/BatchFeedForm';
import { ClickHouseObjectsPanel } from '../../components/common/ClickHouseObjectsPanel';
import { schemaApi } from '../../api/schema';
import { RunHistoryPanel } from '../../components/batchFeeds/RunHistoryPanel';
import {
  useBatchFeed,
  useUpdateBatchFeed,
  useDeleteBatchFeed,
  useRunBatchFeed,
  useCancelBatchFeed,
} from '../../hooks/useBatchFeeds';
import { useNotificationStore } from '../../store/notifications';
import type { BatchFeedFormValues } from '../../lib/schemas/batchFeed';
import { formToCreatePayload } from './toPayload';

export function BatchFeedEditPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const { data: feed, isLoading } = useBatchFeed(id);
  const updateMutation = useUpdateBatchFeed();
  const deleteMutation = useDeleteBatchFeed();
  const runMutation = useRunBatchFeed();
  const cancelMutation = useCancelBatchFeed();
  const addNotification = useNotificationStore((s) => s.addNotification);
  const [confirmDelete, setConfirmDelete] = useState(false);

  async function handleSubmit(data: BatchFeedFormValues) {
    if (!id) return;
    try {
      await updateMutation.mutateAsync({ id, data: formToCreatePayload(data, feed?.source_config) });
      addNotification({ type: 'success', message: `Replication "${data.name}" updated.` });
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to update replication.' });
    }
  }

  async function handleRunNow() {
    if (!id) return;
    try {
      await runMutation.mutateAsync(id);
      addNotification({ type: 'success', message: 'Run queued.' });
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to start run.' });
    }
  }

  async function handleCancel() {
    if (!id) return;
    try {
      await cancelMutation.mutateAsync(id);
      addNotification({ type: 'info', message: 'Cancel requested. Will stop after the current batch.' });
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to cancel.' });
    }
  }

  async function handleDelete() {
    if (!id) return;
    try {
      await deleteMutation.mutateAsync(id);
      addNotification({ type: 'success', message: 'Replication deleted.' });
      navigate('/batch-feeds');
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to delete replication.' });
    }
  }

  if (isLoading || !feed) {
    return (
      <div>
        <PageHeader title="Loading…" />
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title={feed.name}
        description={feed.description ?? undefined}
        actions={
          <div className="flex" style={{ gap: 8 }}>
            <Button variant="ghost" onClick={() => navigate('/batch-feeds')}>
              <ArrowLeft style={{ width: 15, height: 15 }} />
              Back
            </Button>
            <Button
              variant="secondary"
              onClick={handleRunNow}
              loading={runMutation.isPending}
              title={
                feed.load_mode === 'cdc'
                  ? "Loads the table's current rows into ClickHouse once. Enable the replication first so CDC is already capturing."
                  : undefined
              }
            >
              <Play style={{ width: 15, height: 15 }} />
              {feed.load_mode === 'cdc' ? 'Seed Now' : 'Run Now'}
            </Button>
            <Button variant="secondary" onClick={handleCancel} loading={cancelMutation.isPending}>
              <Square style={{ width: 15, height: 15 }} />
              Cancel Run
            </Button>
            <Button variant="danger" onClick={() => setConfirmDelete(true)}>
              <Trash2 style={{ width: 15, height: 15 }} />
              Delete
            </Button>
          </div>
        }
      />
      <div style={{ maxWidth: 1200, margin: '0 auto' }}>
        <BatchFeedForm
          defaultValues={feed}
          isEditing
          onSubmit={handleSubmit}
          loading={updateMutation.isPending}
        />
        {feed.load_mode === 'cdc' && (
          <div style={{ marginTop: 16 }}>
            <ClickHouseObjectsPanel origin="feed" originRef={feed.id} rebuild={() => schemaApi.buildFeed(feed.id)} />
          </div>
        )}
        <div style={{ marginTop: 16 }}>
          <RunHistoryPanel feedId={feed.id} currentTarget={`${feed.target_type}: ${feed.target_schema}.${feed.target_table}`} />
        </div>
      </div>

      <ConfirmDialog
        open={confirmDelete}
        onClose={() => setConfirmDelete(false)}
        title="Delete replication?"
        message={`This will permanently delete "${feed.name}" and its run history. The target table in ct_data is left in place.`}
        confirmLabel="Delete"
        variant="danger"
        onConfirm={async () => {
          await handleDelete();
          setConfirmDelete(false);
        }}
        loading={deleteMutation.isPending}
      />
    </div>
  );
}
