import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { settingsApi } from '../api/settings';

const KEY = ['settings', 'event-clickhouse-connection'];

export function useEventClickhouseConnection() {
  return useQuery({ queryKey: KEY, queryFn: settingsApi.getEventClickhouseConnection });
}

export function useSetEventClickhouseConnection() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (connectionId: string | null) =>
      settingsApi.setEventClickhouseConnection(connectionId),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
  });
}
