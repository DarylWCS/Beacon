import { describe, it, expect, vi, beforeEach } from 'vitest'
import { renderHook, waitFor, act } from '@testing-library/react'
import { QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { makeClient } from '../test/queryWrapper'
import { useAlerts, useMarkRead, useMarkAllRead } from './useAlerts'
import { atlasApi } from '../api/atlas'
import type { Alert } from '../types/alert'

function wrapper(client = makeClient()) {
  return ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

const A = (id: string, unread: boolean): Alert => ({
  id, sev: 'low', icon: 'alert', title: 't' + id, meta: 'm', time: '1m', unread,
  detail: { summary: '', stats: [], series: [1], seriesLabel: '', actions: [] },
})

beforeEach(() => vi.restoreAllMocks())

describe('useAlerts', () => {
  it('loads alerts', async () => {
    vi.spyOn(atlasApi, 'listAlerts').mockResolvedValue([A('a1', true)])
    const { result } = renderHook(() => useAlerts(), { wrapper: wrapper() })
    await waitFor(() => expect(result.current.data?.[0].id).toBe('a1'))
  })
})

describe('useMarkRead', () => {
  it('optimistically clears one alert unread flag and calls the API', async () => {
    const spy = vi.spyOn(atlasApi, 'markRead').mockResolvedValue({ status: 'ok' })
    const client = makeClient()
    client.setQueryData<Alert[]>(['alerts'], [A('a1', true), A('a2', true)])
    const { result } = renderHook(() => useMarkRead(), { wrapper: wrapper(client) })
    act(() => { result.current.mutate('a1') })
    await waitFor(() => {
      const data = client.getQueryData<Alert[]>(['alerts'])!
      expect(data.find((a) => a.id === 'a1')!.unread).toBe(false)
      expect(data.find((a) => a.id === 'a2')!.unread).toBe(true)
    })
    expect(spy).toHaveBeenCalledWith('a1')
  })
})

describe('useMarkAllRead', () => {
  it('optimistically clears every unread flag and calls the API', async () => {
    const spy = vi.spyOn(atlasApi, 'markAllRead').mockResolvedValue({ status: 'ok' })
    const client = makeClient()
    client.setQueryData<Alert[]>(['alerts'], [A('a1', true), A('a2', true)])
    const { result } = renderHook(() => useMarkAllRead(), { wrapper: wrapper(client) })
    act(() => { result.current.mutate() })
    await waitFor(() => {
      const data = client.getQueryData<Alert[]>(['alerts'])!
      expect(data.every((a) => !a.unread)).toBe(true)
    })
    expect(spy).toHaveBeenCalled()
  })
})
