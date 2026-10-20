const BASE_URL = import.meta.env.VITE_API_URL || '/api/v1';

/** A failed request. `message` is what it always was; `status` and the parsed `detail`
 *  (or whole body) are there for callers that need the structure, e.g. a list of problems. */
export class ApiError extends Error {
  status: number;
  detail: unknown;
  body: unknown;

  constructor(message: string, status: number, detail: unknown, body: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    this.body = body;
  }
}

/** The name typed once on the Schema pages, sent as X-CT-User until ct-api has sign-in
 *  (schema manager plan P5). */
export const WHO_KEY = 'ct.user';

export function whoHeader(): Record<string, string> {
  try {
    const who = localStorage.getItem(WHO_KEY);
    return who ? { 'X-CT-User': who } : {};
  } catch {
    return {};
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const url = `${BASE_URL}${path}`;
  const options: RequestInit = {
    method,
    headers: { 'Content-Type': 'application/json', ...whoHeader() },
  };
  if (body !== undefined) {
    options.body = JSON.stringify(body);
  }

  const response = await fetch(url, options);

  if (!response.ok) {
    let message = `Request failed with status ${response.status}`;
    let detail: unknown;
    let errBody: unknown;
    try {
      errBody = await response.json();
      detail = (errBody as { detail?: unknown })?.detail;
      if (detail) message = typeof detail === 'string' ? detail : JSON.stringify(detail);
    } catch { /* use default */ }
    throw new ApiError(message, response.status, detail, errBody);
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
  patch<T>(path: string, body?: unknown): Promise<T> {
    return request<T>('PATCH', path, body);
  },
  delete(path: string): Promise<void> {
    return request<void>('DELETE', path);
  },
};
