import { apiClient } from './client';
import type { ListResponse } from '../types/common';
import type { EventType, EventTypeCreate, EventTypeUpdate } from '../types/event';

export const eventsApi = {
  async list(): Promise<ListResponse<EventType>> {
    const items = await apiClient.get<EventType[]>('/event-types');
    return { data: items, total: items.length };
  },
  getById: (id: string) => apiClient.get<EventType>(`/event-types/${id}`),
  create: (data: EventTypeCreate) => apiClient.post<EventType>('/event-types', data),
  update: (id: string, data: EventTypeUpdate) => apiClient.put<EventType>(`/event-types/${id}`, data),
  delete: (id: string) => apiClient.delete(`/event-types/${id}`),
};
