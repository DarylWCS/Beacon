/**
 * Calls the ct_batch control plane (port 8002) for run-now / cancel /
 * discover-columns. Routed through the /batch proxy in vite (dev) and
 * nginx (prod), so the UI doesn't need to know the host directly.
 */

import type { DiscoveredColumn } from '../types/batchFeed';

const BASE_URL = import.meta.env.VITE_BATCH_API_URL || '/batch';

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await fetch(`${BASE_URL}${path}`, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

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

export const batchControlApi = {
  health: () => request<{ status: string; scheduled_feeds: string[]; known_source_types: string[] }>('GET', '/health'),
  runNow: (feedId: string) => request<{ job_id: string }>('POST', `/feeds/${feedId}/run`),
  cancel: (feedId: string) => request<{ requested: boolean }>('POST', `/feeds/${feedId}/cancel`),
  discoverColumns: (sourceType: string, sourceConfig: Record<string, unknown>) =>
    request<{ columns: DiscoveredColumn[] }>('POST', `/sources/${sourceType}/discover`, {
      source_config: sourceConfig,
    }),
  discoverColumnsByConnection: (connectionId: string, sourceConfig: Record<string, unknown>) =>
    request<{ columns: DiscoveredColumn[] }>('POST', '/connections/discover', {
      connection_id: connectionId,
      source_config: sourceConfig,
    }),
  testConnection: (payload: {
    connection_id?: string;
    conn_type?: string;
    params?: Record<string, unknown>;
    secrets?: Record<string, unknown>;
  }) => request<{ ok: boolean; detail: string }>('POST', '/connections/test', payload),
};
