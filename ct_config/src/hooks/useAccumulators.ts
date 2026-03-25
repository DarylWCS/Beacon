import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { accumulatorsApi } from '../api/accumulators';
import type { AccumulatorCreate, AccumulatorUpdate } from '../types/accumulator';

const KEY = 'accumulators';

export function useAccumulators() {
  return useQuery({
    queryKey: [KEY],
    queryFn: () => accumulatorsApi.list(),
  });
}

export function useAccumulator(id: string | undefined) {
  return useQuery({
    queryKey: [KEY, id],
    queryFn: () => accumulatorsApi.getById(id!),
    enabled: !!id,
  });
}

export function useCreateAccumulator() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: AccumulatorCreate) => accumulatorsApi.create(data),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [KEY] }); },
  });
}

export function useUpdateAccumulator() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: AccumulatorUpdate }) => accumulatorsApi.update(id, data),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [KEY] }); },
  });
}

export function useDeleteAccumulator() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => accumulatorsApi.delete(id),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [KEY] }); },
  });
}
