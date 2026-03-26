import { apiClient, USE_REAL_API } from './client';
import { useCDCMappingsStore } from '../mocks/store';
import type { ListResponse } from '../types/common';
import type { CDCMapping, CDCMappingCreate, CDCMappingUpdate } from '../types/cdcMapping';

const delay = (ms = 100) => new Promise((r) => setTimeout(r, ms));

const mockApi = {
  async list(): Promise<ListResponse<CDCMapping>> {
    await delay();
    const items = useCDCMappingsStore.getState().getAll();
    return { data: items, total: items.length };
  },
  async getById(id: string): Promise<CDCMapping> {
    await delay();
    const item = useCDCMappingsStore.getState().getById(id);
    if (!item) throw new Error(`CDC Mapping "${id}" not found`);
    return item;
  },
  async create(data: CDCMappingCreate): Promise<CDCMapping> {
    await delay(150);
    return useCDCMappingsStore.getState().add(data);
  },
  async update(id: string, data: CDCMappingUpdate): Promise<CDCMapping> {
    await delay(150);
    const item = useCDCMappingsStore.getState().update(id, data);
    if (!item) throw new Error(`CDC Mapping "${id}" not found`);
    return item;
  },
  async delete(id: string): Promise<void> {
    await delay(150);
    useCDCMappingsStore.getState().remove(id);
  },
};

const realApi = {
  async list(): Promise<ListResponse<CDCMapping>> {
    const items = await apiClient.get<CDCMapping[]>('/api/v1/cdc-mappings');
    return { data: items, total: items.length };
  },
  getById: (id: string) => apiClient.get<CDCMapping>(`/api/v1/cdc-mappings/${id}`),
  create: (data: CDCMappingCreate) => apiClient.post<CDCMapping>('/api/v1/cdc-mappings', data),
  update: (id: string, data: CDCMappingUpdate) => apiClient.put<CDCMapping>(`/api/v1/cdc-mappings/${id}`, data),
  delete: (id: string) => apiClient.delete(`/api/v1/cdc-mappings/${id}`),
};

export const cdcMappingsApi = USE_REAL_API ? realApi : mockApi;
