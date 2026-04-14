import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, Trash2 } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { LoadingSpinner } from '../../components/common/LoadingSpinner';
import { ConfirmDialog } from '../../components/common/ConfirmDialog';
import { CDCMappingForm } from '../../components/cdcMappings/CDCMappingForm';
import { useCDCMapping, useUpdateCDCMapping, useDeleteCDCMapping } from '../../hooks/useCDCMappings';
import { useNotificationStore } from '../../store/notifications';
import type { CDCMappingFormValues } from '../../lib/schemas/cdcMapping';

export function CDCMappingEditPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const addNotification = useNotificationStore((s) => s.addNotification);

  const { data: mapping, isLoading } = useCDCMapping(id);
  const updateMutation = useUpdateCDCMapping();
  const deleteMutation = useDeleteCDCMapping();
  const [showDeleteDialog, setShowDeleteDialog] = useState(false);

  async function handleSubmit(data: CDCMappingFormValues) {
    if (!id) return;
    try {
      await updateMutation.mutateAsync({
        id,
        data: {
          name: data.name,
          source_table: data.source_table,
          source_schema: data.source_schema,
          operations: data.operations,
          event_type: data.event_type,
          field_mappings: data.field_mappings.map((fm) => ({
            source_column: fm.source_column,
            target_field: fm.target_field,
            transform: fm.transform || null,
          })),
          computed_fields: (data.computed_fields || []).map((cf) => ({
            target_field: cf.target_field,
            expression: cf.expression,
          })),
          lookups: (data.lookups || []).map((lk) => ({
            lookup_schema: lk.lookup_schema,
            lookup_table: lk.lookup_table,
            join_columns: lk.join_columns.map((jc) => ({
              source_column: jc.source_column,
              lookup_column: jc.lookup_column,
            })),
            field_mappings: lk.field_mappings.map((fm) => ({
              lookup_column: fm.lookup_column,
              target_field: fm.target_field,
              transform: fm.transform || null,
            })),
          })),
          change_columns: (data.change_columns || []).filter(Boolean),
          row_filter: data.row_filter || '',
          trigger_field: data.trigger_field || null,
          trigger_from: data.trigger_from || null,
          trigger_to: data.trigger_to || null,
          active: data.active,
          description: data.description || '',
        },
      });
      addNotification({ type: 'success', message: `Mapping "${data.name}" updated.` });
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to update mapping.' });
    }
  }

  async function handleDelete() {
    if (!id) return;
    try {
      await deleteMutation.mutateAsync(id);
      addNotification({ type: 'success', message: 'Mapping deleted.' });
      navigate('/cdc-mappings');
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to delete mapping.' });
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

  if (!mapping) {
    return (
      <div className="text-center" style={{ padding: '64px 0' }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)' }}>Mapping not found</h2>
        <div style={{ marginTop: 16 }}>
          <Button variant="secondary" onClick={() => navigate('/cdc-mappings')}>Back to Mappings</Button>
        </div>
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title={`Edit: ${mapping.name}`}
        actions={
          <div className="flex items-center" style={{ gap: 8 }}>
            <Button variant="ghost" onClick={() => navigate('/cdc-mappings')}>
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
      <div style={{ maxWidth: 1200, margin: '0 auto' }}>
        <CDCMappingForm key={mapping.id} defaultValues={mapping} isEditing onSubmit={handleSubmit} loading={updateMutation.isPending} />
      </div>
      <ConfirmDialog
        open={showDeleteDialog}
        onClose={() => setShowDeleteDialog(false)}
        onConfirm={handleDelete}
        title="Delete CDC Mapping"
        message={`Are you sure you want to delete "${mapping.name}"? The transformer will stop processing events for this mapping.`}
        confirmLabel="Delete"
        variant="danger"
        loading={deleteMutation.isPending}
      />
    </div>
  );
}
