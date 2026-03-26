import { apiClient, USE_REAL_API } from './client';
import { useEventTypesStore } from '../mocks/store';
import type { ListResponse } from '../types/common';
import type { EventType, EventTypeCreate, EventTypeUpdate } from '../types/event';

const delay = (ms = 100) => new Promise((r) => setTimeout(r, ms));

const mockApi = {
  async list(): Promise<ListResponse<EventType>> {
    await delay();
    const items = useEventTypesStore.getState().getAll();
    return { data: items, total: items.length };
  },
  async getById(id: string): Promise<EventType> {
    await delay();
    const item = useEventTypesStore.getState().getById(id);
    if (!item) throw new Error(`Event type "${id}" not found`);
    return item;
  },
  async create(data: EventTypeCreate): Promise<EventType> {
    await delay(150);
    return useEventTypesStore.getState().add(data);
  },
  async update(id: string, data: EventTypeUpdate): Promise<EventType> {
    await delay(150);
    const item = useEventTypesStore.getState().update(id, data);
    if (!item) throw new Error(`Event type "${id}" not found`);
    return item;
  },
  async delete(id: string): Promise<void> {
    await delay(150);
    useEventTypesStore.getState().remove(id);
  },
};

const realApi = {
  async list(): Promise<ListResponse<EventType>> {
    const items = await apiClient.get<EventType[]>('/api/v1/event-types');
    return { data: items, total: items.length };
  },
  getById: (id: string) => apiClient.get<EventType>(`/api/v1/event-types/${id}`),
  create: (data: EventTypeCreate) => apiClient.post<EventType>('/api/v1/event-types', data),
  update: (id: string, data: EventTypeUpdate) => apiClient.put<EventType>(`/api/v1/event-types/${id}`, data),
  delete: (id: string) => apiClient.delete(`/api/v1/event-types/${id}`),
};

export const eventsApi = USE_REAL_API ? realApi : mockApi;
