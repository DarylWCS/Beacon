import { apiClient } from './client';
import type { OdataCandidate, OdataInfo, OdataView, OdataViewIn } from '../types/odata';

export const odataApi = {
  info: () => apiClient.get<OdataInfo>('/odata/info'),
  listViews: () => apiClient.get<OdataView[]>('/odata/views'),
  candidates: () => apiClient.get<OdataCandidate[]>('/odata/views/candidates'),
  putView: (view: string, data: OdataViewIn) =>
    apiClient.put<OdataView>(`/odata/views/${encodeURIComponent(view)}`, data),
  deleteView: (view: string) => apiClient.delete(`/odata/views/${encodeURIComponent(view)}`),
  seedDetail: () => apiClient.post<{ added: number; enabled: number }>('/odata/views/seed-detail'),
};
