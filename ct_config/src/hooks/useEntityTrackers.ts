import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { entityTrackersApi } from '../api/entityTrackers';
import type { EntityTrackerCreate, EntityTrackerUpdate } from '../types/entityTracker';

const KEY = 'entityTrackers';

export function useEntityTrackers() {
  return useQuery({
    queryKey: [KEY],
    queryFn: () => entityTrackersApi.list(),
  });
}

export function useEntityTracker(id: string | undefined) {
  return useQuery({
    queryKey: [KEY, id],
    queryFn: () => entityTrackersApi.getById(id!),
    enabled: !!id,
  });
}

export function useCreateEntityTracker() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: EntityTrackerCreate) => entityTrackersApi.create(data),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [KEY] }); },
  });
}

export function useUpdateEntityTracker() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: EntityTrackerUpdate }) => entityTrackersApi.update(id, data),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [KEY] }); },
  });
}

export function useDeleteEntityTracker() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => entityTrackersApi.delete(id),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [KEY] }); },
  });
}
