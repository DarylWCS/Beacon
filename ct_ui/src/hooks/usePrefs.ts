import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { atlasApi } from '../api/atlas'
import type { PrefsUpdate } from '../types/board'

const PREFS = 'prefs'

export function usePrefs() {
  return useQuery({ queryKey: [PREFS], queryFn: () => atlasApi.getPrefs() })
}

export function useUpdatePrefs() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (patch: PrefsUpdate) => atlasApi.updatePrefs(patch),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [PREFS] }) },
  })
}
