import { apiClient } from './client';
import type { ListResponse } from '../types/common';
import type { EntityTracker, EntityTrackerCreate, EntityTrackerUpdate } from '../types/entityTracker';

export const entityTrackersApi = {
  async list(): Promise<ListResponse<EntityTracker>> {
    const items = await apiClient.get<EntityTracker[]>('/entity-trackers');
    return { data: items, total: items.length };
  },
  getById: (id: string) => apiClient.get<EntityTracker>(`/entity-trackers/${id}`),
  create: (data: EntityTrackerCreate) => apiClient.post<EntityTracker>('/entity-trackers', data),
  update: (id: string, data: EntityTrackerUpdate) => apiClient.put<EntityTracker>(`/entity-trackers/${id}`, data),
  delete: (id: string) => apiClient.delete(`/entity-trackers/${id}`),
};
