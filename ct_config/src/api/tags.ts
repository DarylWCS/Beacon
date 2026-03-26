import { apiClient, USE_REAL_API } from './client';
import { useTagsStore } from '../mocks/store';
import type { ListResponse } from '../types/common';
import type { Tag, TagCreate, TagUpdate } from '../types/tag';

const delay = (ms = 100) => new Promise((r) => setTimeout(r, ms));

const mockApi = {
  async list(): Promise<ListResponse<Tag>> {
    await delay();
    const items = useTagsStore.getState().getAll();
    return { data: items, total: items.length };
  },
  async getById(id: string): Promise<Tag> {
    await delay();
    const item = useTagsStore.getState().getById(id);
    if (!item) throw new Error(`Tag "${id}" not found`);
    return item;
  },
  async create(data: TagCreate): Promise<Tag> {
    await delay(150);
    return useTagsStore.getState().add(data);
  },
  async update(id: string, data: TagUpdate): Promise<Tag> {
    await delay(150);
    const item = useTagsStore.getState().update(id, data);
    if (!item) throw new Error(`Tag "${id}" not found`);
    return item;
  },
  async delete(id: string): Promise<void> {
    await delay(150);
    useTagsStore.getState().remove(id);
  },
};

const realApi = {
  async list(): Promise<ListResponse<Tag>> {
    const items = await apiClient.get<Tag[]>('/api/v1/tags');
    return { data: items, total: items.length };
  },
  getById: (id: string) => apiClient.get<Tag>(`/api/v1/tags/${id}`),
  create: (data: TagCreate) => apiClient.post<Tag>('/api/v1/tags', data),
  update: (id: string, data: TagUpdate) => apiClient.put<Tag>(`/api/v1/tags/${id}`, data),
  delete: (id: string) => apiClient.delete(`/api/v1/tags/${id}`),
};

export const tagsApi = USE_REAL_API ? realApi : mockApi;
