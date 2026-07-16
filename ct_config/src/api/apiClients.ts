import { apiClient } from './client';
import type { ApiClient, ApiClientCreate, ApiClientCreated } from '../types/apiClient';

export const apiClientsApi = {
  list: () => apiClient.get<ApiClient[]>('/api-clients'),
  create: (data: ApiClientCreate) => apiClient.post<ApiClientCreated>('/api-clients', data),
  update: (id: string, data: Partial<ApiClientCreate> & { enabled?: boolean }) =>
    apiClient.patch<ApiClient>(`/api-clients/${id}`, data),
  revoke: (id: string) => apiClient.post<ApiClient>(`/api-clients/${id}/revoke`),
};
