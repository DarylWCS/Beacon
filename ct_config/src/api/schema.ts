import { apiClient } from './client';
import type {
  SchemaCheckSummary, SchemaEnvironment, SchemaObject, SchemaObjectDetail, SchemaRun, SchemaTarget,
  SchemaTargetSuggestion,
} from '../types/schema';

const BASE_URL = import.meta.env.VITE_API_URL || '/api/v1';

export interface ObjectFilters {
  database?: string;
  kind?: string;
  layer?: string;
  origin?: string;
  target?: string;
  status?: string;
}

function qs(params: Record<string, string | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v) p.set(k, v);
  const s = p.toString();
  return s ? `?${s}` : '';
}

/** Check a target, streaming its log lines (server-sent events) to `onLine`. */
async function streamCheck(targetId: string, onLine: (line: string) => void): Promise<SchemaCheckSummary> {
  const res = await fetch(`${BASE_URL}/schema/targets/${targetId}/check?stream=true`, { method: 'POST' });
  if (!res.ok || !res.body) throw new Error(`Check failed to start (${res.status})`);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let summary: SchemaCheckSummary | null = null;
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let cut;
    while ((cut = buffer.indexOf('\n\n')) >= 0) {
      const frame = buffer.slice(0, cut);
      buffer = buffer.slice(cut + 2);
      const event = /^event: (.*)$/m.exec(frame)?.[1];
      const data = /^data: (.*)$/m.exec(frame)?.[1];
      if (!event || !data) continue;
      const payload = JSON.parse(data);
      if (event === 'log') onLine(payload.line);
      else if (event === 'done') summary = payload.summary;
      else if (event === 'error') throw new Error(payload.message ?? 'Check failed');
    }
  }
  if (!summary) throw new Error('The check ended without a result');
  return summary;
}

export const schemaApi = {
  objects: (f: ObjectFilters) => apiClient.get<SchemaObject[]>(`/schema/objects${qs({ ...f })}`),
  object: (id: string) => apiClient.get<SchemaObjectDetail>(`/schema/objects/${encodeURIComponent(id)}`),
  showCreate: (targetId: string, id: string) =>
    apiClient.get<{ ddl: string | null }>(`/schema/targets/${targetId}/show-create/${encodeURIComponent(id)}`),
  syncRegistry: () =>
    apiClient.post<{ objects: number; added: number; retired: number }>('/schema/registry/sync'),
  targets: () => apiClient.get<SchemaTarget[]>('/schema/targets'),
  suggestions: () => apiClient.get<SchemaTargetSuggestion[]>('/schema/target-suggestions'),
  addTarget: (data: { connection_id: string; environment: SchemaEnvironment; is_reference?: boolean }) =>
    apiClient.post<SchemaTarget>('/schema/targets', data),
  updateTarget: (id: string, data: { environment?: SchemaEnvironment; is_reference?: boolean; name?: string }) =>
    apiClient.put<SchemaTarget>(`/schema/targets/${id}`, data),
  deleteTarget: (id: string) => apiClient.delete(`/schema/targets/${id}`),
  runs: (id: string) => apiClient.get<SchemaRun[]>(`/schema/targets/${id}/runs`),
  streamCheck,
};
