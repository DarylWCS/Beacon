import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, Code2, Copy, RefreshCw, Trash2 } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { LoadingSpinner } from '../../components/common/LoadingSpinner';
import { ConfirmDialog } from '../../components/common/ConfirmDialog';
import { AccumulatorForm } from '../../components/accumulators/AccumulatorForm';
import { ClickHouseObjectsPanel } from '../../components/common/ClickHouseObjectsPanel';
import { BuildStatusChip } from '../../components/accumulators/BuildStatusChip';
import {
  useAccumulator, useBuildAccumulator, useDeleteAccumulator, useMeasureDdl, useUpdateAccumulator,
} from '../../hooks/useAccumulators';
import { useNotificationStore } from '../../store/notifications';
import { toPayload, type AccumulatorFormValues } from '../../lib/schemas/accumulator';

export function AccumulatorEditPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const addNotification = useNotificationStore((s) => s.addNotification);

  const { data: measure, isLoading } = useAccumulator(id);
  const updateMutation = useUpdateAccumulator();
  const deleteMutation = useDeleteAccumulator();
  const buildMutation = useBuildAccumulator();
  const [showDeleteDialog, setShowDeleteDialog] = useState(false);
  const [showDdl, setShowDdl] = useState(false);
  const ddl = useMeasureDdl(id, showDdl);

  function report(saved: { build_status: string; build_error: string | null; view_name: string }, verb: string) {
    if (saved.build_status === 'live') {
      addNotification({ type: 'success', message: `Measure "${id}" ${verb}. ${saved.view_name} is live.` });
    } else {
      addNotification({ type: 'warning', message: `Measure "${id}" ${verb}, but its view did not build: ${saved.build_error}` });
    }
  }

  async function handleSubmit(data: AccumulatorFormValues) {
    if (!id) return;
    const payload: Partial<ReturnType<typeof toPayload>> = toPayload(data);
    delete payload.id;                                     // the id never changes
    try {
      report(await updateMutation.mutateAsync({ id, data: payload }), 'saved');
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Could not save the measure.' });
    }
  }

  async function handleRebuild() {
    if (!id) return;
    try {
      report(await buildMutation.mutateAsync(id), 'rebuilt');
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Could not rebuild the measure.' });
    }
  }

  async function handleDelete() {
    if (!id) return;
    try {
      await deleteMutation.mutateAsync(id);
      addNotification({ type: 'success', message: 'Measure deleted.' });
      navigate('/accumulators');
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Could not delete the measure.' });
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

  if (!measure) {
    return (
      <div className="text-center" style={{ padding: '64px 0' }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)' }}>Measure not found</h2>
        <div style={{ marginTop: 16 }}>
          <Button variant="secondary" onClick={() => navigate('/accumulators')}>Back to Measures</Button>
        </div>
      </div>
    );
  }

  const status = (
    <div className="flex items-start" style={{ gap: 12, justifyContent: 'space-between', flexWrap: 'wrap' }}>
      <BuildStatusChip measure={measure} showError />
      <div className="flex" style={{ gap: 8 }}>
        <Button type="button" variant="ghost" size="sm" onClick={() => setShowDdl((v) => !v)}>
          <Code2 style={{ width: 14, height: 14 }} /> {showDdl ? 'Hide SQL' : 'Show SQL'}
        </Button>
        <Button type="button" variant="secondary" size="sm" onClick={handleRebuild} loading={buildMutation.isPending}>
          <RefreshCw style={{ width: 14, height: 14 }} /> Rebuild
        </Button>
      </div>
      {showDdl && (
        <pre style={{ width: '100%', marginTop: 4, padding: 12, background: 'var(--c-bg-subtle)', borderRadius: 8,
                      fontSize: 11, overflowX: 'auto', whiteSpace: 'pre' }}>
          {ddl.isLoading ? 'Loading…' : ddl.isError ? (ddl.error as Error).message : ddl.data}
        </pre>
      )}
    </div>
  );

  return (
    <div>
      <PageHeader
        title={`Edit: ${measure.display_name}`}
        description={measure.view_name}
        actions={
          <div className="flex items-center" style={{ gap: 8 }}>
            <Button variant="ghost" onClick={() => navigate('/accumulators')}>
              <ArrowLeft style={{ width: 15, height: 15 }} />
              Back
            </Button>
            <Button variant="secondary" onClick={() => navigate('/accumulators/new', { state: { copyFrom: measure } })}>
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
        <AccumulatorForm key={`${measure.id}-${measure.definition_version}-${measure.updated_at}`} defaultValues={measure}
                         isEditing onSubmit={handleSubmit} loading={updateMutation.isPending} status={status} />
        <div style={{ marginTop: 16 }}>
          <ClickHouseObjectsPanel origin="measure" originRef={measure.id} />
        </div>
      </div>
      <ConfirmDialog
        open={showDeleteDialog}
        onClose={() => setShowDeleteDialog(false)}
        onConfirm={handleDelete}
        title="Delete measure"
        message={`Delete "${measure.id}" and its view ${measure.view_name}? Power BI reports that read it will stop working. A measure a metric uses cannot be deleted.`}
        confirmLabel="Delete"
        variant="danger"
        loading={deleteMutation.isPending}
      />
    </div>
  );
}
