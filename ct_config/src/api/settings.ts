import { apiClient } from './client';
import type { EventClickhouseConnection } from '../types/appSettings';

export const settingsApi = {
  getEventClickhouseConnection: () =>
    apiClient.get<EventClickhouseConnection>('/settings/event-clickhouse-connection'),
  setEventClickhouseConnection: (connection_id: string | null) =>
    apiClient.put<EventClickhouseConnection>('/settings/event-clickhouse-connection', { connection_id }),
};
