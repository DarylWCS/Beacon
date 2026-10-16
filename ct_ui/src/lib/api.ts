const BASE_URL = import.meta.env.VITE_API_URL || '/api/v1'

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const options: RequestInit = { method, headers: { 'Content-Type': 'application/json' } }
  if (body !== undefined) options.body = JSON.stringify(body)

  const response = await fetch(`${BASE_URL}${path}`, options)
  if (!response.ok) {
    let message = `Request failed with status ${response.status}`
    try {
      const err = await response.json()
      if (err.detail) message = typeof err.detail === 'string' ? err.detail : JSON.stringify(err.detail)
    } catch { /* use default */ }
    throw new Error(message)
  }
  if (response.status === 204) return undefined as T
  return response.json()
}

export const apiClient = {
  get: <T>(path: string) => request<T>('GET', path),
  post: <T>(path: string, body?: unknown) => request<T>('POST', path, body),
  patch: <T>(path: string, body?: unknown) => request<T>('PATCH', path, body),
  put: <T>(path: string, body?: unknown) => request<T>('PUT', path, body),
  delete: (path: string) => request<void>('DELETE', path),
}
