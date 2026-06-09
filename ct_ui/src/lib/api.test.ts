import { describe, it, expect, vi, afterEach } from 'vitest'
import { apiClient } from './api'

afterEach(() => vi.unstubAllGlobals())

function mockFetch(status: number, body: unknown) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(
    status === 204 ? null : JSON.stringify(body),
    { status, headers: { 'Content-Type': 'application/json' } },
  )))
}

describe('apiClient', () => {
  it('GET parses JSON from /api/v1', async () => {
    mockFetch(200, [{ id: 'b1' }])
    const out = await apiClient.get<{ id: string }[]>('/boards')
    expect(out).toEqual([{ id: 'b1' }])
    expect(fetch).toHaveBeenCalledWith('/api/v1/boards', expect.objectContaining({ method: 'GET' }))
  })
  it('POST sends a JSON body', async () => {
    mockFetch(201, { id: 'b2', name: 'X' })
    const out = await apiClient.post<{ id: string }>('/boards', { name: 'X' })
    expect(out).toEqual({ id: 'b2', name: 'X' })
    const [, opts] = (fetch as unknown as ReturnType<typeof vi.fn>).mock.calls[0]
    expect(opts.method).toBe('POST')
    expect(JSON.parse(opts.body)).toEqual({ name: 'X' })
  })
  it('DELETE tolerates 204 with no body', async () => {
    mockFetch(204, null)
    await expect(apiClient.delete('/cards/x')).resolves.toBeUndefined()
  })
  it('throws the detail message on error', async () => {
    mockFetch(404, { detail: 'Board not found' })
    await expect(apiClient.get('/boards/nope')).rejects.toThrow('Board not found')
  })
})
