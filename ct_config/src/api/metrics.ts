import { apiClient } from './client';
import type { ListResponse } from '../types/common';
import type { Metric, MetricCreate, MetricUpdate } from '../types/metric';

export const metricsApi = {
  async list(): Promise<ListResponse<Metric>> {
    const items = await apiClient.get<Metric[]>('/metrics');
    return { data: items, total: items.length };
  },
  getById: (id: string) => apiClient.get<Metric>(`/metrics/${id}`),
  create: (data: MetricCreate) => apiClient.post<Metric>('/metrics', data),
  update: (id: string, data: MetricUpdate) => apiClient.put<Metric>(`/metrics/${id}`, data),
  delete: (id: string) => apiClient.delete(`/metrics/${id}`),
  /** The metric and its measures as Power BI DAX measures. */
  async dax(id: string): Promise<string> {
    const base = import.meta.env.VITE_API_URL || '/api/v1';
    const r = await fetch(`${base}/metrics/${id}/dax`);
    if (!r.ok) throw new Error(`Request failed with status ${r.status}`);
    return r.text();
  },
};
