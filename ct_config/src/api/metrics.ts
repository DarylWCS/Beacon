import { apiClient, USE_REAL_API } from './client';
import { useMetricsStore } from '../mocks/store';
import type { ListResponse } from '../types/common';
import type { Metric, MetricCreate, MetricUpdate } from '../types/metric';

const delay = (ms = 100) => new Promise((r) => setTimeout(r, ms));

const mockApi = {
  async list(): Promise<ListResponse<Metric>> {
    await delay();
    const items = useMetricsStore.getState().getAll();
    return { data: items, total: items.length };
  },
  async getById(id: string): Promise<Metric> {
    await delay();
    const item = useMetricsStore.getState().getById(id);
    if (!item) throw new Error(`Metric "${id}" not found`);
    return item;
  },
  async create(data: MetricCreate): Promise<Metric> {
    await delay(150);
    return useMetricsStore.getState().add(data);
  },
  async update(id: string, data: MetricUpdate): Promise<Metric> {
    await delay(150);
    const item = useMetricsStore.getState().update(id, data);
    if (!item) throw new Error(`Metric "${id}" not found`);
    return item;
  },
  async delete(id: string): Promise<void> {
    await delay(150);
    useMetricsStore.getState().remove(id);
  },
};

const realApi = {
  async list(): Promise<ListResponse<Metric>> {
    const items = await apiClient.get<Metric[]>('/api/v1/metrics');
    return { data: items, total: items.length };
  },
  getById: (id: string) => apiClient.get<Metric>(`/api/v1/metrics/${id}`),
  create: (data: MetricCreate) => apiClient.post<Metric>('/api/v1/metrics', data),
  update: (id: string, data: MetricUpdate) => apiClient.put<Metric>(`/api/v1/metrics/${id}`, data),
  delete: (id: string) => apiClient.delete(`/api/v1/metrics/${id}`),
};

export const metricsApi = USE_REAL_API ? realApi : mockApi;
