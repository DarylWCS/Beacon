import { describe, it, expect, vi, beforeEach } from 'vitest'
import { renderHook, waitFor, act } from '@testing-library/react'
import { QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { makeClient } from '../test/queryWrapper'
import { useGroups, useCreateGroup, useDeleteGroup } from './useGroups'
import { atlasApi } from '../api/atlas'

function wrapper(client = makeClient()) {
  return ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

beforeEach(() => vi.restoreAllMocks())

describe('useGroups', () => {
  it('loads groups', async () => {
    vi.spyOn(atlasApi, 'listGroups').mockResolvedValue([{ id: 'g1', name: 'Ops', position: 0 }])
    const { result } = renderHook(() => useGroups(), { wrapper: wrapper() })
    await waitFor(() => expect(result.current.data?.[0].name).toBe('Ops'))
  })

  it('createGroup invalidates groups and boards', async () => {
    const create = vi.spyOn(atlasApi, 'createGroup').mockResolvedValue({ id: 'g2', name: 'Finance', position: 1 })
    const client = makeClient()
    const invalidate = vi.spyOn(client, 'invalidateQueries')
    const { result } = renderHook(() => useCreateGroup(), { wrapper: wrapper(client) })
    await act(async () => { await result.current.mutateAsync('Finance') })
    expect(create).toHaveBeenCalledWith('Finance')
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['groups'] })
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['boards'] })
  })

  it('deleteGroup calls the API', async () => {
    const del = vi.spyOn(atlasApi, 'deleteGroup').mockResolvedValue(undefined as never)
    const { result } = renderHook(() => useDeleteGroup(), { wrapper: wrapper() })
    await act(async () => { await result.current.mutateAsync('g1') })
    expect(del).toHaveBeenCalledWith('g1')
  })
})
