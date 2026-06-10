import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { atlasApi } from '../api/atlas'

const GROUPS = 'groups'
const BOARDS = 'boards'

export function useGroups() {
  return useQuery({ queryKey: [GROUPS], queryFn: () => atlasApi.listGroups() })
}

// Group mutations invalidate both queries: deleting/renaming a group changes the
// group list, and deleting one also re-parents boards (their group_id changes).
function useGroupMutation<V, D = unknown>(fn: (vars: V) => Promise<D>) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: fn,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: [GROUPS] })
      qc.invalidateQueries({ queryKey: [BOARDS] })
    },
  })
}

export const useCreateGroup = () => useGroupMutation((name: string) => atlasApi.createGroup(name))
export const useRenameGroup = () => useGroupMutation(({ id, name }: { id: string; name: string }) => atlasApi.renameGroup(id, name))
export const useDeleteGroup = () => useGroupMutation((id: string) => atlasApi.deleteGroup(id))
