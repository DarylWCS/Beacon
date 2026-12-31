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
  it('keeps the last of several quick picks over a read that was already under way', async () => {
    const client = makeClient()
    let finishRead: (p: Prefs) => void = () => {}
    vi.spyOn(atlasApi, 'getPrefs')
      .mockResolvedValueOnce(PREFS)
      .mockImplementationOnce(() => new Promise((r) => { finishRead = r }))
      .mockResolvedValue({ ...PREFS, accent: '#0E8F8A' })
    vi.spyOn(atlasApi, 'updatePrefs').mockResolvedValue(PREFS)
    const { result } = renderHook(() => ({ q: usePrefs(), m: useUpdatePrefs() }), { wrapper: wrapper(client) })
    await waitFor(() => expect(result.current.q.data).toBeDefined())
    const seen: string[] = []
    act(() => { void client.invalidateQueries({ queryKey: ['prefs'] }) })
    await act(async () => {
      const saved = result.current.m.mutateAsync({ accent: '#0E8F8A' })
      client.getQueryCache().subscribe(() => seen.push(client.getQueryData<Prefs>(['prefs'])!.accent))
      finishRead({ ...PREFS, accent: '#D0362D' })
      await saved
    })
    await waitFor(() => expect(client.isFetching()).toBe(0))
    expect(client.getQueryData<Prefs>(['prefs'])!.accent).toBe('#0E8F8A')
    expect(seen).not.toContain('#D0362D')
  })
})
