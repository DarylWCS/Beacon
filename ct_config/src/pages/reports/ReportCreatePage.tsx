import { useNavigate } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { ReportForm } from '../../components/reports/ReportForm';
import { useCreateReport } from '../../hooks/useReports';
import { useNotificationStore } from '../../store/notifications';
import { reportFromForm, type ReportFormValues } from '../../lib/schemas/report';

export function ReportCreatePage() {
  const navigate = useNavigate();
  const createMutation = useCreateReport();
  const addNotification = useNotificationStore((s) => s.addNotification);

  async function handleSubmit(data: ReportFormValues) {
    try {
      const saved = await createMutation.mutateAsync({ id: data.id, ...reportFromForm(data) });
      addNotification({ type: 'success', message: `Report "${saved.id}" created.` });
      navigate('/reports');
      return saved;
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to create report.' });
      throw err;
    }
  }

  return (
    <div>
      <PageHeader
        title="Create Report"
        actions={
          <Button variant="ghost" onClick={() => navigate('/reports')}>
            <ArrowLeft style={{ width: 15, height: 15 }} />
            Back to Reports
          </Button>
        }
      />
      <div style={{ maxWidth: 960, margin: '0 auto' }}>
        <ReportForm onSubmit={handleSubmit} loading={createMutation.isPending} />
      </div>
    </div>
  );
}
