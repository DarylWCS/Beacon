import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { connectionsApi } from '../api/connections';
import type { ConnectionCreate, ConnectionUpdate } from '../types/connection';

const KEY = ['connections'];

export function useConnections() {
  return useQuery({ queryKey: KEY, queryFn: connectionsApi.list });
}

export function useConnection(id: string) {
  return useQuery({ queryKey: [...KEY, id], queryFn: () => connectionsApi.getById(id), enabled: !!id });
}

export function useCreateConnection() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: ConnectionCreate) => connectionsApi.create(data),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
  });
}

export function useUpdateConnection(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: ConnectionUpdate) => connectionsApi.update(id, data),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
  });
}

export function useDeleteConnection() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => connectionsApi.delete(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
  });
}
