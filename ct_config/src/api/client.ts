const BASE_URL = import.meta.env.VITE_API_URL || '';

/** True when a real API backend URL is configured via VITE_API_URL */
export const USE_REAL_API = !!import.meta.env.VITE_API_URL;

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const url = `${BASE_URL}${path}`;
  const options: RequestInit = {
    method,
    headers: { 'Content-Type': 'application/json' },
  };
  if (body !== undefined) {
    options.body = JSON.stringify(body);
  }

  const response = await fetch(url, options);

  if (!response.ok) {
    let message = `Request failed with status ${response.status}`;
    try {
      const err = await response.json();
      if (err.detail) message = typeof err.detail === 'string' ? err.detail : JSON.stringify(err.detail);
    } catch { /* use default */ }
    throw new Error(message);
  }

  if (response.status === 204) return undefined as T;
  return response.json();
}

export const apiClient = {
  get<T>(path: string): Promise<T> {
    return request<T>('GET', path);
  },
  post<T>(path: string, body?: unknown): Promise<T> {
    return request<T>('POST', path, body);
  },
  put<T>(path: string, body?: unknown): Promise<T> {
    return request<T>('PUT', path, body);
  },
  delete(path: string): Promise<void> {
    return request<void>('DELETE', path);
  },
};
