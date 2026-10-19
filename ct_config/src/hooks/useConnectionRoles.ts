/**
 * The "which connection does this job use?" settings.
 *
 * Each is one row in app_settings holding a connection id. Adding a connection and
 * choosing what it is used for are separate steps: the list below creates it, these
 * pick it. Mirrors useEventClickhouseConnection, which came first.
 */
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { settingsApi } from '../api/settings';

const QUERY_CH_KEY = ['settings', 'query-clickhouse-connection'];
const CDC_SOURCE_KEY = ['settings', 'cdc-source-connection'];
const ODATA_CH_KEY = ['settings', 'odata-clickhouse-connection'];

export function useQueryClickhouseConnection() {
  return useQuery({ queryKey: QUERY_CH_KEY, queryFn: settingsApi.getQueryClickhouseConnection });
}

export function useSetQueryClickhouseConnection() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (connectionId: string | null) =>
      settingsApi.setQueryClickhouseConnection(connectionId),
    onSuccess: () => qc.invalidateQueries({ queryKey: QUERY_CH_KEY }),
  });
}

export function useCdcSourceConnection() {
  return useQuery({ queryKey: CDC_SOURCE_KEY, queryFn: settingsApi.getCdcSourceConnection });
}

export function useSetCdcSourceConnection() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (connectionId: string | null) =>
      settingsApi.setCdcSourceConnection(connectionId),
    onSuccess: () => qc.invalidateQueries({ queryKey: CDC_SOURCE_KEY }),
  });
}

export function useOdataClickhouseConnection() {
  return useQuery({ queryKey: ODATA_CH_KEY, queryFn: settingsApi.getOdataClickhouseConnection });
}

export function useSetOdataClickhouseConnection() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (connectionId: string | null) =>
      settingsApi.setOdataClickhouseConnection(connectionId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ODATA_CH_KEY }),
  });
}
