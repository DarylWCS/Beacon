import { apiClient } from './client';
import type { Connection, ConnectionCreate, ConnectionUpdate } from '../types/connection';

export const connectionsApi = {
  list: () => apiClient.get<Connection[]>('/connections'),
  getById: (id: string) => apiClient.get<Connection>(`/connections/${id}`),
  create: (data: ConnectionCreate) => apiClient.post<Connection>('/connections', data),
  update: (id: string, data: ConnectionUpdate) => apiClient.patch<Connection>(`/connections/${id}`, data),
  delete: (id: string) => apiClient.delete(`/connections/${id}`),
};
