import { apiClient, whoHeader } from './client';
import type {
  BootstrapResult, CatalogDomains, PipelineOverview, ChangeEntryIn, GlossaryTerm, ObjectCatalogue, SchemaChange, SchemaCheckSummary, SchemaEnvironment, SchemaMigration, SchemaObject,
  SchemaObjectDetail, SchemaRelease, SchemaRun, SchemaTarget, SchemaTargetSuggestion, ValidationProblem,
} from '../types/schema';

const BASE_URL = import.meta.env.VITE_API_URL || '/api/v1';

export interface ObjectFilters {
  database?: string;
  kind?: string;
  layer?: string;
  origin?: string;
  target?: string;
  status?: string;
  origin_ref?: string;
}

function qs(params: Record<string, string | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v) p.set(k, v);
  const s = p.toString();
  return s ? `?${s}` : '';
}

/** POST a streamed run (server-sent events): `log` lines go to `onLine`, `done` carries the
 *  result (`summary` for a check, `result` for an apply or roll back). */
async function streamPost<T>(path: string, onLine: (line: string) => void): Promise<T> {
  const res = await fetch(`${BASE_URL}${path}`, { method: 'POST', headers: { ...whoHeader() } });
  if (!res.ok || !res.body) {
    let msg = `Request failed (${res.status})`;
    try { const b = await res.json(); msg = typeof b.detail === 'string' ? b.detail : JSON.stringify(b.detail); } catch { /* keep */ }
    throw new Error(msg);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let result: T | null = null;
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
      else if (event === 'done') result = payload.summary ?? payload.result;
      else if (event === 'error') throw new Error(payload.message ?? 'The run failed');
    }
  }
  if (!result) throw new Error('The run ended without a result');
  return result;
}

const streamCheck = (targetId: string, onLine: (line: string) => void) =>
  streamPost<SchemaCheckSummary>(`/schema/targets/${targetId}/check?stream=true`, onLine);

export interface ApplyResult { ok: boolean; error: string | null; output?: string; schema_version: string | null }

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
  initTarget: (id: string) => apiClient.post<{ ok: boolean; schema_version: string | null }>(`/schema/targets/${id}/init`),
  applyPending: (id: string) =>
    apiClient.post<{ results: { version: string; ok: boolean; error: string | null }[] }>(`/schema/targets/${id}/apply-pending`),
  migrations: () => apiClient.get<SchemaMigration[]>('/schema/migrations'),
  changes: () => apiClient.get<SchemaChange[]>('/schema/changes'),
  change: (id: string) => apiClient.get<SchemaChange>(`/schema/changes/${id}`),
  createChange: (title: string, description?: string) =>
    apiClient.post<SchemaChange>('/schema/changes', { title, description }),
  updateChange: (id: string, data: { title?: string; description?: string; objects?: ChangeEntryIn[] }) =>
    apiClient.put<SchemaChange>(`/schema/changes/${id}`, data),
  deleteChange: (id: string) => apiClient.delete(`/schema/changes/${id}`),
  propose: (id: string) => apiClient.post<SchemaChange>(`/schema/changes/${id}/propose`),
  validate: (id: string) => apiClient.post<{ ok: boolean; problems: ValidationProblem[] }>(`/schema/changes/${id}/validate`),
  submit: (id: string) => apiClient.post<SchemaChange>(`/schema/changes/${id}/submit`),
  approve: (id: string) => apiClient.post<SchemaChange>(`/schema/changes/${id}/approve`),
  apply: (id: string, target: string, onLine: (l: string) => void) =>
    streamPost<ApplyResult>(`/schema/changes/${id}/apply?target=${target}&stream=true`, onLine),
  rollback: (id: string, target: string, onLine: (l: string) => void) =>
    streamPost<ApplyResult>(`/schema/changes/${id}/rollback?target=${target}&stream=true`, onLine),
  releases: () => apiClient.get<SchemaRelease[]>('/schema/releases'),
  createRelease: (tag: string, notes?: string) => apiClient.post<SchemaRelease>('/schema/releases', { tag, notes }),
  rebuildObject: (id: string) => apiClient.post<unknown>(`/schema/objects/${encodeURIComponent(id)}/rebuild`),
  buildFeed: (feedId: string) => apiClient.post<{ built: string[]; missing_sources: string[] }>(`/schema/feeds/${feedId}/build`),
  bootstrap: (id: string, onLine: (l: string) => void) =>
    streamPost<BootstrapResult>(`/schema/targets/${id}/bootstrap?stream=true`, onLine),
  glossary: () => apiClient.get<GlossaryTerm[]>('/schema/catalog/glossary'),
  putTerm: (term: string, data: Omit<GlossaryTerm, 'term' | 'updated_by' | 'updated_at'>) =>
    apiClient.put<GlossaryTerm>(`/schema/catalog/glossary/${encodeURIComponent(term)}`, data),
  deleteTerm: (term: string) => apiClient.delete(`/schema/catalog/glossary/${encodeURIComponent(term)}`),
  domains: () => apiClient.get<CatalogDomains>('/schema/catalog/domains'),
  pipeline: () => apiClient.get<PipelineOverview>('/schema/pipeline'),
  putDomains: (data: CatalogDomains) => apiClient.put<CatalogDomains>('/schema/catalog/domains', data),
  putDescription: (id: string, data: { description?: string | null; grain?: string | null; domain?: string | null;
                                        columns?: { name: string; description: string | null }[] }) =>
    apiClient.put<ObjectCatalogue & { comment: { applied: number; error: string | null } }>(
      `/schema/objects/${encodeURIComponent(id)}/description`, data),
  exportUrl: (format: 'json' | 'markdown') => `${BASE_URL}/schema/catalog/export?format=${format}`,
  snapshotUrl: (tag: string) => `${BASE_URL}/schema/releases/${encodeURIComponent(tag)}/snapshot`,
};
