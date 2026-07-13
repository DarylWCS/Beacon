import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { batchFeedsApi } from '../api/batchFeeds';
import { batchControlApi } from '../api/batchControl';
import type { BatchFeedCreate, BatchFeedUpdate } from '../types/batchFeed';

const KEY = 'batchFeeds';
const RUNS_KEY = 'batchFeedRuns';

export function useBatchFeeds() {
  return useQuery({
    queryKey: [KEY],
    queryFn: () => batchFeedsApi.list(),
  });
}

export function useBatchFeed(id: string | undefined) {
  return useQuery({
    queryKey: [KEY, id],
    queryFn: () => batchFeedsApi.getById(id!),
    enabled: !!id,
  });
}

export function useBatchFeedRuns(id: string | undefined, limit = 20, opts?: { refetchInterval?: number }) {
  return useQuery({
    queryKey: [RUNS_KEY, id, limit],
    queryFn: () => batchFeedsApi.listRuns(id!, limit),
    enabled: !!id,
    refetchInterval: opts?.refetchInterval,
  });
}

export function useCreateBatchFeed() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: BatchFeedCreate) => batchFeedsApi.create(data),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [KEY] }); },
  });
}

export function useUpdateBatchFeed() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: BatchFeedUpdate }) => batchFeedsApi.update(id, data),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [KEY] }); },
  });
}

export function useDeleteBatchFeed() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => batchFeedsApi.delete(id),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [KEY] }); },
  });
}

export function useRunBatchFeed() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => batchControlApi.runNow(id),
    onSuccess: (_, id) => {
      qc.invalidateQueries({ queryKey: [RUNS_KEY, id] });
    },
  });
}

export function useCancelBatchFeed() {
  return useMutation({
    mutationFn: (id: string) => batchControlApi.cancel(id),
  });
}

export function useDiscoverColumns() {
  return useMutation({
    mutationFn: ({ sourceType, sourceConfig }: { sourceType: string; sourceConfig: Record<string, unknown> }) =>
      batchControlApi.discoverColumns(sourceType, sourceConfig),
  });
}

export function useDiscoverColumnsByConnection() {
  return useMutation({
    mutationFn: ({ connectionId, sourceConfig }: { connectionId: string; sourceConfig: Record<string, unknown> }) =>
      batchControlApi.discoverColumnsByConnection(connectionId, sourceConfig),
  });
}
