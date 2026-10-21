import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { schemaApi, type ObjectFilters } from '../api/schema';
import type { SchemaCheckSummary, SchemaEnvironment } from '../types/schema';

const TARGETS_KEY = ['schema', 'targets'];

export function useSchemaTargets() {
  return useQuery({ queryKey: TARGETS_KEY, queryFn: schemaApi.targets });
}

export function useSchemaTargetSuggestions(enabled = true) {
  return useQuery({ queryKey: ['schema', 'suggestions'], queryFn: schemaApi.suggestions, enabled });
}

export function useSchemaObjects(filters: ObjectFilters, refetchMs?: number) {
  return useQuery({
    queryKey: ['schema', 'objects', filters], queryFn: () => schemaApi.objects(filters),
    refetchInterval: refetchMs,
  });
}

export function usePipeline() {
  return useQuery({ queryKey: ['schema', 'pipeline'], queryFn: schemaApi.pipeline });
}

export function useSchemaObject(id: string) {
  return useQuery({ queryKey: ['schema', 'object', id], queryFn: () => schemaApi.object(id) });
}

/** SHOW CREATE on one target; reads ClickHouse, so only when asked for. */
export function useShowCreate(targetId: string | null, id: string) {
  return useQuery({
    queryKey: ['schema', 'show-create', targetId, id],
    queryFn: () => schemaApi.showCreate(targetId as string, id),
    enabled: !!targetId,
    retry: false,
  });
}

export function useSchemaRuns(targetId: string | null) {
  return useQuery({
    queryKey: ['schema', 'runs', targetId],
    queryFn: () => schemaApi.runs(targetId as string),
    enabled: !!targetId,
  });
}

export function useAddSchemaTarget() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: schemaApi.addTarget,
    onSuccess: () => qc.invalidateQueries({ queryKey: ['schema'] }),
  });
}

export function useUpdateSchemaTarget() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: { environment?: SchemaEnvironment; is_reference?: boolean } }) =>
      schemaApi.updateTarget(id, data),
    onSuccess: () => qc.invalidateQueries({ queryKey: TARGETS_KEY }),
  });
}

export function useDeleteSchemaTarget() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: schemaApi.deleteTarget,
    onSuccess: () => qc.invalidateQueries({ queryKey: ['schema'] }),
  });
}

/** Run a check with its log streamed in; the lists refresh when it finishes. */
export function useSchemaCheck() {
  const qc = useQueryClient();
  const [running, setRunning] = useState<string | null>(null);
  const [log, setLog] = useState<string[]>([]);
  const [result, setResult] = useState<SchemaCheckSummary | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function run(targetId: string) {
    setRunning(targetId);
    setLog([]);
    setResult(null);
    setError(null);
    try {
      setResult(await schemaApi.streamCheck(targetId, (line) => setLog((l) => [...l, line])));
    } catch (e) {
      setError(String((e as Error).message ?? e));
    } finally {
      setRunning(null);
      qc.invalidateQueries({ queryKey: ['schema'] });
    }
  }
  return { run, running, log, result, error };
}

export function useSchemaChanges() {
  return useQuery({ queryKey: ['schema', 'changes'], queryFn: schemaApi.changes });
}

export function useSchemaChange(id: string) {
  return useQuery({ queryKey: ['schema', 'change', id], queryFn: () => schemaApi.change(id) });
}

export function useSchemaMigrations() {
  return useQuery({ queryKey: ['schema', 'migrations'], queryFn: schemaApi.migrations });
}

export function useSchemaReleases() {
  return useQuery({ queryKey: ['schema', 'releases'], queryFn: schemaApi.releases });
}

/** Any schema write: every schema list refreshes afterwards. */
export function useSchemaMutation<A, R>(fn: (arg: A) => Promise<R>) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: fn, onSuccess: () => qc.invalidateQueries({ queryKey: ['schema'] }) });
}

/** Apply or roll back with the Houseplant log streamed in. */
export function useSchemaRun() {
  const qc = useQueryClient();
  const [running, setRunning] = useState<string | null>(null);
  const [log, setLog] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);

  async function run(key: string, fn: (onLine: (l: string) => void) => Promise<{ ok: boolean; error: string | null }>) {
    setRunning(key);
    setLog([]);
    setError(null);
    try {
      const r = await fn((line) => setLog((l) => [...l, line]));
      if (!r.ok) setError(r.error ?? 'failed');
    } catch (e) {
      setError(String((e as Error).message ?? e));
    } finally {
      setRunning(null);
      qc.invalidateQueries({ queryKey: ['schema'] });
    }
  }
  return { run, running, log, error };
}
