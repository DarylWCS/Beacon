import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { atlasApi } from '../api/atlas'
import type { Prefs, PrefsUpdate } from '../types/board'

const PREFS = 'prefs'

export function usePrefs() {
  return useQuery({ queryKey: [PREFS], queryFn: () => atlasApi.getPrefs() })
}

/** Saves a patch and shows it at once. A read already under way is dropped, and the read
 *  after a save waits for the last of several quick saves: either could otherwise put an
 *  older value back over the one just picked. */
export function useUpdatePrefs() {
  const qc = useQueryClient()
  return useMutation({
    mutationKey: [PREFS],
    mutationFn: (patch: PrefsUpdate) => atlasApi.updatePrefs(patch),
    onMutate: async (patch) => {
      await qc.cancelQueries({ queryKey: [PREFS] })
      qc.setQueryData<Prefs>([PREFS], (p) => (p ? { ...p, ...patch } : p))
    },
    onSuccess: () => {
      if (qc.isMutating({ mutationKey: [PREFS] }) === 1) qc.invalidateQueries({ queryKey: [PREFS] })
    },
  })
}
