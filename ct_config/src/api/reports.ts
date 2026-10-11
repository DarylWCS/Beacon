import { apiClient } from './client';
import type { ListResponse } from '../types/common';
import type {
  Report,
  ReportCreate,
  ReportUpdate,
  ReportPreviewRequest,
  ReportRunRequest,
  ReportRunResponse,
} from '../types/report';

export const reportsApi = {
  async list(): Promise<ListResponse<Report>> {
    const items = await apiClient.get<Report[]>('/reports');
    return { data: items, total: items.length };
  },
  getById: (id: string) => apiClient.get<Report>(`/reports/${id}`),
  create: (data: ReportCreate) => apiClient.post<Report>('/reports', data),
  update: (id: string, data: ReportUpdate) => apiClient.put<Report>(`/reports/${id}`, data),
  delete: (id: string) => apiClient.delete(`/reports/${id}`),
  /** Test-run a definition that is not saved yet. */
  preview: (body: ReportPreviewRequest) => apiClient.post<ReportRunResponse>('/reports/preview', body),
  run: (id: string, body: ReportRunRequest) => apiClient.post<ReportRunResponse>(`/reports/${id}/run`, body),
};
