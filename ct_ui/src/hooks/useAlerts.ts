import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { atlasApi } from '../api/atlas'
import type { Alert } from '../types/alert'

const ALERTS = 'alerts'

export function useAlerts() {
  return useQuery({ queryKey: [ALERTS], queryFn: () => atlasApi.listAlerts() })
}

export function useMarkRead() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => atlasApi.markRead(id),
    onMutate: async (id: string) => {
      await qc.cancelQueries({ queryKey: [ALERTS] })
      const prev = qc.getQueryData<Alert[]>([ALERTS])
      if (prev) qc.setQueryData<Alert[]>([ALERTS], prev.map((a) => (a.id === id ? { ...a, unread: false } : a)))
      return { prev }
    },
    onError: (_e, _id, ctx) => { if (ctx?.prev) qc.setQueryData([ALERTS], ctx.prev) },
    onSettled: () => { qc.invalidateQueries({ queryKey: [ALERTS] }) },
  })
}

export function useMarkAllRead() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => atlasApi.markAllRead(),
    onMutate: async () => {
      await qc.cancelQueries({ queryKey: [ALERTS] })
      const prev = qc.getQueryData<Alert[]>([ALERTS])
      if (prev) qc.setQueryData<Alert[]>([ALERTS], prev.map((a) => ({ ...a, unread: false })))
      return { prev }
    },
    onError: (_e, _v, ctx) => { if (ctx?.prev) qc.setQueryData([ALERTS], ctx.prev) },
    onSettled: () => { qc.invalidateQueries({ queryKey: [ALERTS] }) },
  })
}
