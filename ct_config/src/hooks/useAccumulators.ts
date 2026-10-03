import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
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

export function useMeasureSources() {
  return useQuery({
    queryKey: [KEY, 'sources'],
    queryFn: () => accumulatorsApi.sources(),
    staleTime: 60_000,
  });
}

export function useMeasureDdl(id: string | undefined, enabled: boolean) {
  return useQuery({
    queryKey: [KEY, id, 'ddl'],
    queryFn: () => accumulatorsApi.ddl(id!),
    enabled: !!id && enabled,
    retry: false,
  });
}

function useInvalidating<TArgs, TResult>(fn: (args: TArgs) => Promise<TResult>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: [KEY] });
      // Saving or deleting a measure can change which metrics evaluate.
      qc.invalidateQueries({ queryKey: ['metrics'] });
    },
  });
}

export function useCreateAccumulator() {
  return useInvalidating((data: AccumulatorCreate) => accumulatorsApi.create(data));
}

export function useUpdateAccumulator() {
  return useInvalidating(({ id, data }: { id: string; data: AccumulatorUpdate }) => accumulatorsApi.update(id, data));
}

export function useDeleteAccumulator() {
  return useInvalidating((id: string) => accumulatorsApi.delete(id));
}

export function useBuildAccumulator() {
  return useInvalidating((id: string) => accumulatorsApi.build(id));
}

export function usePreviewMeasure() {
  return useMutation({ mutationFn: (data: AccumulatorCreate) => accumulatorsApi.preview(data) });
}
