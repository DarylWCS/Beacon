import { useNavigate } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { CDCMappingForm } from '../../components/cdcMappings/CDCMappingForm';
import { useCreateCDCMapping } from '../../hooks/useCDCMappings';
import { useNotificationStore } from '../../store/notifications';
import type { CDCMappingFormValues } from '../../lib/schemas/cdcMapping';

export function CDCMappingCreatePage() {
  const navigate = useNavigate();
  const createMutation = useCreateCDCMapping();
  const addNotification = useNotificationStore((s) => s.addNotification);

  async function handleSubmit(data: CDCMappingFormValues) {
    try {
      await createMutation.mutateAsync({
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
      });
      addNotification({ type: 'success', message: `Mapping "${data.name}" created.` });
      navigate('/cdc-mappings');
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to create mapping.' });
    }
  }

  return (
    <div>
      <PageHeader
        title="Create CDC Mapping"
        actions={
          <Button variant="ghost" onClick={() => navigate('/cdc-mappings')}>
            <ArrowLeft style={{ width: 15, height: 15 }} />
            Back to Mappings
          </Button>
        }
      />
      <div style={{ maxWidth: 1200, margin: '0 auto' }}>
        <CDCMappingForm onSubmit={handleSubmit} loading={createMutation.isPending} />
      </div>
    </div>
  );
}
