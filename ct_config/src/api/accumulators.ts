import { apiClient, USE_REAL_API } from './client';
import { useAccumulatorsStore } from '../mocks/store';
import type { ListResponse } from '../types/common';
import type { Accumulator, AccumulatorCreate, AccumulatorUpdate } from '../types/accumulator';

const delay = (ms = 100) => new Promise((r) => setTimeout(r, ms));

const mockApi = {
  async list(): Promise<ListResponse<Accumulator>> {
    await delay();
    const items = useAccumulatorsStore.getState().getAll();
    return { data: items, total: items.length };
  },
  async getById(id: string): Promise<Accumulator> {
    await delay();
    const item = useAccumulatorsStore.getState().getById(id);
    if (!item) throw new Error(`Accumulator "${id}" not found`);
    return item;
  },
  async create(data: AccumulatorCreate): Promise<Accumulator> {
    await delay(150);
    return useAccumulatorsStore.getState().add(data);
  },
  async update(id: string, data: AccumulatorUpdate): Promise<Accumulator> {
    await delay(150);
    const item = useAccumulatorsStore.getState().update(id, data);
    if (!item) throw new Error(`Accumulator "${id}" not found`);
    return item;
  },
  async delete(id: string): Promise<void> {
    await delay(150);
    useAccumulatorsStore.getState().remove(id);
  },
};

const realApi = {
  async list(): Promise<ListResponse<Accumulator>> {
    const items = await apiClient.get<Accumulator[]>('/api/v1/accumulators');
    return { data: items, total: items.length };
  },
  getById: (id: string) => apiClient.get<Accumulator>(`/api/v1/accumulators/${id}`),
  create: (data: AccumulatorCreate) => apiClient.post<Accumulator>('/api/v1/accumulators', data),
  update: (id: string, data: AccumulatorUpdate) => apiClient.put<Accumulator>(`/api/v1/accumulators/${id}`, data),
  delete: (id: string) => apiClient.delete(`/api/v1/accumulators/${id}`),
};

export const accumulatorsApi = USE_REAL_API ? realApi : mockApi;
