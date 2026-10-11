import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { reportsApi } from '../api/reports';
import type { ReportCreate, ReportUpdate, ReportPreviewRequest, ReportRunRequest } from '../types/report';

const KEY = 'reports';

export function useReports() {
  return useQuery({
    queryKey: [KEY],
    queryFn: () => reportsApi.list(),
  });
}

export function useReport(id: string | undefined) {
  return useQuery({
    queryKey: [KEY, id],
    queryFn: () => reportsApi.getById(id!),
    enabled: !!id,
  });
}

export function useCreateReport() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: ReportCreate) => reportsApi.create(data),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [KEY] }); },
  });
}

export function useUpdateReport() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: ReportUpdate }) => reportsApi.update(id, data),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [KEY] }); },
  });
}

export function useDeleteReport() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => reportsApi.delete(id),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [KEY] }); },
  });
}

/** Test-run an unsaved definition. Writes nothing, so it invalidates nothing. */
export function usePreviewReport() {
  return useMutation({
    mutationFn: (body: ReportPreviewRequest) => reportsApi.preview(body),
  });
}

export function useRunReport() {
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: ReportRunRequest }) => reportsApi.run(id, body),
  });
}
