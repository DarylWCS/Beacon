import { apiClient } from './client';
import type { ListResponse } from '../types/common';
import type { BatchFeed, BatchFeedCreate, BatchFeedUpdate, BatchFeedRun } from '../types/batchFeed';

export const batchFeedsApi = {
  async list(): Promise<ListResponse<BatchFeed>> {
    const items = await apiClient.get<BatchFeed[]>('/batch-feeds');
    return { data: items, total: items.length };
  },
  getById: (id: string) => apiClient.get<BatchFeed>(`/batch-feeds/${id}`),
  create: (data: BatchFeedCreate) => apiClient.post<BatchFeed>('/batch-feeds', data),
  update: (id: string, data: BatchFeedUpdate) => apiClient.put<BatchFeed>(`/batch-feeds/${id}`, data),
  delete: (id: string) => apiClient.delete(`/batch-feeds/${id}`),
  listRuns: (id: string, limit = 20) =>
    apiClient.get<BatchFeedRun[]>(`/batch-feeds/${id}/runs?limit=${limit}`),
};
