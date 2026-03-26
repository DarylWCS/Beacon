import { apiClient } from './client';
import type { ListResponse } from '../types/common';
import type { Tag, TagCreate, TagUpdate } from '../types/tag';

export const tagsApi = {
  async list(): Promise<ListResponse<Tag>> {
    const items = await apiClient.get<Tag[]>('/tags');
    return { data: items, total: items.length };
  },
  getById: (id: string) => apiClient.get<Tag>(`/tags/${id}`),
  create: (data: TagCreate) => apiClient.post<Tag>('/tags', data),
  update: (id: string, data: TagUpdate) => apiClient.put<Tag>(`/tags/${id}`, data),
  delete: (id: string) => apiClient.delete(`/tags/${id}`),
};
