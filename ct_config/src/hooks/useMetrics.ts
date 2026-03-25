import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { metricsApi } from '../api/metrics';
import type { MetricCreate, MetricUpdate } from '../types/metric';

const KEY = 'metrics';

export function useMetrics() {
  return useQuery({
    queryKey: [KEY],
    queryFn: () => metricsApi.list(),
  });
}

export function useMetric(id: string | undefined) {
  return useQuery({
    queryKey: [KEY, id],
    queryFn: () => metricsApi.getById(id!),
    enabled: !!id,
  });
}

export function useCreateMetric() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: MetricCreate) => metricsApi.create(data),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [KEY] }); },
  });
}

export function useUpdateMetric() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: MetricUpdate }) => metricsApi.update(id, data),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [KEY] }); },
  });
}

export function useDeleteMetric() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => metricsApi.delete(id),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [KEY] }); },
  });
}
