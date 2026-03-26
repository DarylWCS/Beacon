import { apiClient } from './client';
import type { ListResponse } from '../types/common';
import type { Accumulator, AccumulatorCreate, AccumulatorUpdate } from '../types/accumulator';

export const accumulatorsApi = {
  async list(): Promise<ListResponse<Accumulator>> {
    const items = await apiClient.get<Accumulator[]>('/accumulators');
    return { data: items, total: items.length };
  },
  getById: (id: string) => apiClient.get<Accumulator>(`/accumulators/${id}`),
  create: (data: AccumulatorCreate) => apiClient.post<Accumulator>('/accumulators', data),
  update: (id: string, data: AccumulatorUpdate) => apiClient.put<Accumulator>(`/accumulators/${id}`, data),
  delete: (id: string) => apiClient.delete(`/accumulators/${id}`),
};
