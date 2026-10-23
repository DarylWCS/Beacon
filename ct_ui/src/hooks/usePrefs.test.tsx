import { describe, it, expect, vi, beforeEach } from 'vitest'
import { renderHook, waitFor, act } from '@testing-library/react'
import { QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { makeClient } from '../test/queryWrapper'
import { usePrefs, useUpdatePrefs } from './usePrefs'
import { atlasApi } from '../api/atlas'
import type { Prefs } from '../types/board'

const PREFS: Prefs = { theme: 'calm', accent: 'oklch(0.58 0.15 252)', density: 'comfortable', chat_side: 'right', rail_open: true, chat_open: true, dotgrid: false }
function wrapper(client = makeClient()) {
  return ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>
}
beforeEach(() => vi.restoreAllMocks())

describe('usePrefs', () => {
  it('loads prefs', async () => {
    vi.spyOn(atlasApi, 'getPrefs').mockResolvedValue(PREFS)
    const { result } = renderHook(() => usePrefs(), { wrapper: wrapper() })
    await waitFor(() => expect(result.current.data?.theme).toBe('calm'))
  })
  it('useUpdatePrefs patches and invalidates', async () => {
    const upd = vi.spyOn(atlasApi, 'updatePrefs').mockResolvedValue({ ...PREFS, density: 'compact' })
    const client = makeClient()
    const invalidate = vi.spyOn(client, 'invalidateQueries')
    const { result } = renderHook(() => useUpdatePrefs(), { wrapper: wrapper(client) })
    await act(async () => { await result.current.mutateAsync({ density: 'compact' }) })
    expect(upd).toHaveBeenCalledWith({ density: 'compact' })
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['prefs'] })
  })
})
