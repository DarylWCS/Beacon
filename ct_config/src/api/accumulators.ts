import { apiClient } from './client';
import type { ListResponse } from '../types/common';
import type {
  Accumulator, AccumulatorCreate, AccumulatorUpdate, BuildAllResult, MeasurePreview, MeasureSource,
} from '../types/accumulator';

const BASE_URL = import.meta.env.VITE_API_URL || '/api/v1';

export const accumulatorsApi = {
  async list(): Promise<ListResponse<Accumulator>> {
    const items = await apiClient.get<Accumulator[]>('/accumulators');
    return { data: items, total: items.length };
  },
  getById: (id: string) => apiClient.get<Accumulator>(`/accumulators/${id}`),
  create: (data: AccumulatorCreate) => apiClient.post<Accumulator>('/accumulators', data),
  update: (id: string, data: AccumulatorUpdate) => apiClient.put<Accumulator>(`/accumulators/${id}`, data),
  delete: (id: string) => apiClient.delete(`/accumulators/${id}`),

  /** dv_ and rv_ views, then event types, each with its columns. */
  sources: (fresh = false) => apiClient.get<MeasureSource[]>(`/accumulators/sources${fresh ? '?fresh=true' : ''}`),
  /** Builds nothing: the SQL, the first rows and the last 7 days total. */
  preview: (data: AccumulatorCreate) => apiClient.post<MeasurePreview>('/accumulators/preview', data),
  build: (id: string) => apiClient.post<Accumulator>(`/accumulators/${id}/build`),
  buildAll: () => apiClient.post<BuildAllResult>('/accumulators/build'),
  /** The statements a build runs, as text. */
  async ddl(id: string): Promise<string> {
    const r = await fetch(`${BASE_URL}/accumulators/${id}/ddl`);
    if (!r.ok) {
      const body = await r.json().catch(() => ({}));
      throw new Error(body.detail || `Request failed with status ${r.status}`);
    }
    return r.text();
  },
};
