import { apiClient } from './client';
import type {
  CdcSourceConnection,
  EventClickhouseConnection,
  OdataClickhouseConnection,
  QueryClickhouseConnection,
} from '../types/appSettings';

export const settingsApi = {
  getEventClickhouseConnection: () =>
    apiClient.get<EventClickhouseConnection>('/settings/event-clickhouse-connection'),
  setEventClickhouseConnection: (connection_id: string | null) =>
    apiClient.put<EventClickhouseConnection>('/settings/event-clickhouse-connection', { connection_id }),

  getQueryClickhouseConnection: () =>
    apiClient.get<QueryClickhouseConnection>('/settings/query-clickhouse-connection'),
  setQueryClickhouseConnection: (connection_id: string | null) =>
    apiClient.put<QueryClickhouseConnection>('/settings/query-clickhouse-connection', { connection_id }),

  getOdataClickhouseConnection: () =>
    apiClient.get<OdataClickhouseConnection>('/settings/odata-clickhouse-connection'),
  setOdataClickhouseConnection: (connection_id: string | null) =>
    apiClient.put<OdataClickhouseConnection>('/settings/odata-clickhouse-connection', { connection_id }),

  getCdcSourceConnection: () =>
    apiClient.get<CdcSourceConnection>('/settings/cdc-source-connection'),
  setCdcSourceConnection: (connection_id: string | null) =>
    apiClient.put<CdcSourceConnection>('/settings/cdc-source-connection', { connection_id }),
};
