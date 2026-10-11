import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, Trash2 } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { LoadingSpinner } from '../../components/common/LoadingSpinner';
import { ConfirmDialog } from '../../components/common/ConfirmDialog';
import { ReportForm } from '../../components/reports/ReportForm';
import { useReport, useUpdateReport, useDeleteReport } from '../../hooks/useReports';
import { useNotificationStore } from '../../store/notifications';
import { reportFromForm, type ReportFormValues } from '../../lib/schemas/report';

export function ReportEditPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const addNotification = useNotificationStore((s) => s.addNotification);

  const { data: report, isLoading } = useReport(id);
  const updateMutation = useUpdateReport();
  const deleteMutation = useDeleteReport();
  const [showDeleteDialog, setShowDeleteDialog] = useState(false);

  async function handleSubmit(data: ReportFormValues) {
    if (!id) return;
    try {
      const saved = await updateMutation.mutateAsync({ id, data: reportFromForm(data) });
      addNotification({ type: 'success', message: `Report "${id}" updated.` });
      return saved;
    } catch (err) {
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to update report.' });
      throw err;
    }
  }

  async function handleDelete() {
    if (!id) return;
    try {
      await deleteMutation.mutateAsync(id);
      addNotification({ type: 'success', message: 'Report deleted.' });
      navigate('/reports');
    } catch (err) {
      // 409 when cards still use it: the server says which.
      addNotification({ type: 'error', message: err instanceof Error ? err.message : 'Failed to delete report.', duration: 10000 });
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

  if (!report) {
    return (
      <div className="text-center" style={{ padding: '64px 0' }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)' }}>Report not found</h2>
        <div style={{ marginTop: 16 }}>
          <Button variant="secondary" onClick={() => navigate('/reports')}>Back to Reports</Button>
        </div>
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title={`Edit: ${report.name}`}
        actions={
          <div className="flex items-center" style={{ gap: 8 }}>
            <Button variant="ghost" onClick={() => navigate('/reports')}>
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
      <div style={{ maxWidth: 960, margin: '0 auto' }}>
        <ReportForm key={report.id} defaultValues={report} isEditing onSubmit={handleSubmit} loading={updateMutation.isPending} />
      </div>
      <ConfirmDialog
        open={showDeleteDialog}
        onClose={() => setShowDeleteDialog(false)}
        onConfirm={handleDelete}
        title="Delete Report"
        message={`Are you sure you want to delete "${report.id}"? Cards that show it must be removed first. This action cannot be undone.`}
        confirmLabel="Delete"
        variant="danger"
        loading={deleteMutation.isPending}
      />
    </div>
  );
}
