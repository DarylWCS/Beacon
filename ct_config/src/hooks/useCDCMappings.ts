import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { cdcMappingsApi } from '../api/cdcMappings';
import type { CDCMappingCreate, CDCMappingUpdate } from '../types/cdcMapping';

const KEY = 'cdcMappings';

export function useCDCMappings() {
  return useQuery({
    queryKey: [KEY],
    queryFn: () => cdcMappingsApi.list(),
  });
}

export function useCDCMapping(id: string | undefined) {
  return useQuery({
    queryKey: [KEY, id],
    queryFn: () => cdcMappingsApi.getById(id!),
    enabled: !!id,
  });
}

export function useCreateCDCMapping() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: CDCMappingCreate) => cdcMappingsApi.create(data),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [KEY] }); },
  });
}

export function useUpdateCDCMapping() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: CDCMappingUpdate }) => cdcMappingsApi.update(id, data),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [KEY] }); },
  });
}

export function useDeleteCDCMapping() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => cdcMappingsApi.delete(id),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [KEY] }); },
  });
}
