import { apiClient } from './client';
import type { ListResponse } from '../types/common';
import type { CDCMapping, CDCMappingCreate, CDCMappingUpdate } from '../types/cdcMapping';

export const cdcMappingsApi = {
  async list(): Promise<ListResponse<CDCMapping>> {
    const items = await apiClient.get<CDCMapping[]>('/cdc-mappings');
    return { data: items, total: items.length };
  },
  getById: (id: string) => apiClient.get<CDCMapping>(`/cdc-mappings/${id}`),
  create: (data: CDCMappingCreate) => apiClient.post<CDCMapping>('/cdc-mappings', data),
  update: (id: string, data: CDCMappingUpdate) => apiClient.put<CDCMapping>(`/cdc-mappings/${id}`, data),
  delete: (id: string) => apiClient.delete(`/cdc-mappings/${id}`),
};
