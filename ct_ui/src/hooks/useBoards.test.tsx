import { describe, it, expect, vi, beforeEach } from 'vitest'
import { renderHook, waitFor, act } from '@testing-library/react'
import { QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { makeClient } from '../test/queryWrapper'
import { useBoards, useAddCard, useReorderCards } from './useBoards'
import { atlasApi } from '../api/atlas'

function wrapper(client = makeClient()) {
  return ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

beforeEach(() => vi.restoreAllMocks())

describe('useBoards', () => {
  it('loads boards', async () => {
    vi.spyOn(atlasApi, 'listBoards').mockResolvedValue([{ id: 'b1', name: 'Ops', icon: 'home', position: 0, cards: [] }])
    const { result } = renderHook(() => useBoards(), { wrapper: wrapper() })
    await waitFor(() => expect(result.current.data?.[0].name).toBe('Ops'))
  })
})

describe('useAddCard', () => {
  it('calls atlasApi.addCard and invalidates boards', async () => {
    const add = vi.spyOn(atlasApi, 'addCard').mockResolvedValue({ id: 'c1' } as never)
    const client = makeClient()
    const invalidate = vi.spyOn(client, 'invalidateQueries')
    const { result } = renderHook(() => useAddCard(), { wrapper: wrapper(client) })
    await act(async () => { await result.current.mutateAsync({ boardId: 'b1', key: 'otd' }) })
    expect(add).toHaveBeenCalledWith('b1', 'otd')
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['boards'] })
  })
})

describe('useReorderCards', () => {
  it('calls atlasApi.reorderCards with the order array', async () => {
    const reorder = vi.spyOn(atlasApi, 'reorderCards').mockResolvedValue([])
    const { result } = renderHook(() => useReorderCards(), { wrapper: wrapper() })
    await act(async () => { await result.current.mutateAsync({ boardId: 'b1', items: [{ id: 'c1', position: 0 }] }) })
    expect(reorder).toHaveBeenCalledWith('b1', [{ id: 'c1', position: 0 }])
  })
})
