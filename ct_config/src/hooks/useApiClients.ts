import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiClientsApi } from '../api/apiClients';
import type { ApiClientCreate } from '../types/apiClient';

const KEY = ['api-clients'];

export function useApiClients() {
  return useQuery({ queryKey: KEY, queryFn: apiClientsApi.list });
}

export function useCreateApiClient() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: ApiClientCreate) => apiClientsApi.create(data),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
  });
}

export function useUpdateApiClient() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: Parameters<typeof apiClientsApi.update>[1] }) =>
      apiClientsApi.update(id, data),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
  });
}

export function useRevokeApiClient() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => apiClientsApi.revoke(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
  });
}
