import { apiClient } from './client';
import type { ListResponse } from '../types/common';
import type { Metric, MetricCreate, MetricUpdate } from '../types/metric';

export const metricsApi = {
  async list(): Promise<ListResponse<Metric>> {
    const items = await apiClient.get<Metric[]>('/metrics');
    return { data: items, total: items.length };
  },

  getById(id: string): Promise<Metric> {
    return apiClient.get<Metric>(`/metrics/${id}`);
  },

  create(data: MetricCreate): Promise<Metric> {
    return apiClient.post<Metric>('/metrics', data);
  },

  update(id: string, data: MetricUpdate): Promise<Metric> {
    return apiClient.put<Metric>(`/metrics/${id}`, data);
  },

  delete(id: string): Promise<void> {
    return apiClient.delete(`/metrics/${id}`);
  },
};
