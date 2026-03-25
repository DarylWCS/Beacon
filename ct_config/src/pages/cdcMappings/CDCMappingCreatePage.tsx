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
        ...data,
        field_mappings: data.field_mappings.map((fm) => ({
          ...fm,
          transform: fm.transform || null,
        })),
        description: data.description || undefined,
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
      <div style={{ maxWidth: 900, margin: '0 auto' }}>
        <CDCMappingForm onSubmit={handleSubmit} loading={createMutation.isPending} />
      </div>
    </div>
  );
}
