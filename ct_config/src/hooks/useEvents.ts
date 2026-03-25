import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { eventsApi } from '../api/events';
import type { EventTypeCreate, EventTypeUpdate } from '../types/event';

const KEY = 'events';

export function useEvents() {
  return useQuery({
    queryKey: [KEY],
    queryFn: () => eventsApi.list(),
  });
}

export function useEvent(id: string | undefined) {
  return useQuery({
    queryKey: [KEY, id],
    queryFn: () => eventsApi.getById(id!),
    enabled: !!id,
  });
}

export function useCreateEvent() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: EventTypeCreate) => eventsApi.create(data),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [KEY] }); },
  });
}

export function useUpdateEvent() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: EventTypeUpdate }) => eventsApi.update(id, data),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [KEY] }); },
  });
}

export function useDeleteEvent() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => eventsApi.delete(id),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [KEY] }); },
  });
}
