import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { apiClient } from '../../api/client';
import { useEvents } from '../../hooks/useEvents';
import { useCreateApiClient } from '../../hooks/useApiClients';
import type { ApiClientCreated } from '../../types/apiClient';

interface ApiDatasetSummary {
  name: string;
}

// Mirrors ct_writer/schema.py::slug and ct_query/catalog.py::slug exactly:
// lowercase, runs of non-alphanumerics collapsed to '_', leading/trailing '_' trimmed.
function slug(name: string): string {
  return name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '');
}

function useApiDatasets() {
  return useQuery({
    queryKey: ['api-datasets'],
    queryFn: () => apiClient.get<ApiDatasetSummary[]>('/api-datasets'),
  });
}

export function ApiClientCreatePage() {
  const { data: eventsResult } = useEvents();
  const { data: apiDatasets = [] } = useApiDatasets();
  const create = useCreateApiClient();

  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [rateLimitPerMin, setRateLimitPerMin] = useState(120);
  const [maxResultRows, setMaxResultRows] = useState(100000);
  const [selectedDatasets, setSelectedDatasets] = useState<Set<string>>(new Set());
  const [allDatasets, setAllDatasets] = useState(false);
  const [allowSql, setAllowSql] = useState(false);
  const [created, setCreated] = useState<ApiClientCreated | null>(null);
  const [copied, setCopied] = useState(false);

  const eventTypes = eventsResult?.data ?? [];
  const datasetNames: string[] = [];
  for (const et of eventTypes) {
    const s = slug(et.name);
    datasetNames.push(`${s}_raw`);
    if (et.enable_current_table) datasetNames.push(`${s}_current`);
  }
  for (const ds of apiDatasets) {
    if (!datasetNames.includes(ds.name)) datasetNames.push(ds.name);
  }

  function toggleDataset(dsName: string) {
    setSelectedDatasets((prev) => {
      const next = new Set(prev);
      if (next.has(dsName)) next.delete(dsName);
      else next.add(dsName);
      return next;
    });
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const scopes: string[] = [];
    if (allDatasets) {
      scopes.push('dataset:*');
    } else {
      for (const dsName of selectedDatasets) scopes.push(`dataset:${dsName}`);
    }
    if (allowSql) scopes.push('sql');

    create.mutate(
      {
        name,
        description: description || undefined,
        scopes,
        rate_limit_per_min: rateLimitPerMin,
        max_result_rows: maxResultRows,
      },
      {
        onSuccess: (result) => setCreated(result),
        onError: (err) => alert(String(err)),
      },
    );
  }

  async function handleCopy() {
    if (!created) return;
    try {
      await navigator.clipboard.writeText(created.api_key);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      /* clipboard unavailable; user can still select the text manually */
    }
  }

  if (created) {
    return (
      <div className="p-6 max-w-xl space-y-4">
        <h1 className="text-xl font-semibold">API Client created</h1>
        <div className="p-4 rounded border bg-amber-50 border-amber-300">
          <div className="text-sm font-medium text-amber-800 mb-2">
            This key is shown only once. Store it now.
          </div>
          <div className="flex items-center gap-2">
            <code className="block flex-1 p-2 rounded bg-white border text-xs break-all">
              {created.api_key}
            </code>
            <button type="button" onClick={handleCopy} className="px-3 py-2 rounded border text-sm shrink-0">
              {copied ? 'Copied!' : 'Copy'}
            </button>
          </div>
        </div>
        <div className="text-sm text-gray-600">
          Client <span className="font-medium">{created.name}</span> was created with key prefix{' '}
          <code className="text-xs">{created.key_prefix}</code>.
        </div>
        <Link to="/api-clients" className="inline-block px-3 py-2 rounded bg-blue-600 text-white text-sm">
          Done
        </Link>
      </div>
    );
  }

  return (
    <form onSubmit={handleSubmit} className="p-6 max-w-xl space-y-4">
      <h1 className="text-xl font-semibold">New API Client</h1>
      <div>
        <label className="block text-sm font-medium">Name</label>
        <input
          className="border rounded px-2 py-1 w-full"
          value={name}
          onChange={(e) => setName(e.target.value)}
          required
        />
      </div>
      <div>
        <label className="block text-sm font-medium">Description</label>
        <textarea
          className="border rounded px-2 py-1 w-full"
          rows={2}
          value={description}
          onChange={(e) => setDescription(e.target.value)}
        />
      </div>
      <div>
        <label className="block text-sm font-medium">Rate limit (requests / min)</label>
        <input
          className="border rounded px-2 py-1 w-full"
          type="number"
          min={1}
          value={rateLimitPerMin}
          onChange={(e) => setRateLimitPerMin(Number(e.target.value))}
        />
      </div>
      <div>
        <label className="block text-sm font-medium">Max result rows</label>
        <input
          className="border rounded px-2 py-1 w-full"
          type="number"
          min={1}
          value={maxResultRows}
          onChange={(e) => setMaxResultRows(Number(e.target.value))}
        />
      </div>
      <div>
        <label className="block text-sm font-medium mb-1">Scopes</label>
        <label className="flex items-center gap-2 text-sm mb-2">
          <input type="checkbox" checked={allDatasets} onChange={(e) => setAllDatasets(e.target.checked)} />
          All datasets (dataset:*)
        </label>
        <div className="border rounded p-2 max-h-64 overflow-y-auto space-y-1">
          {datasetNames.length === 0 && (
            <div className="text-sm text-gray-500">No datasets available.</div>
          )}
          {datasetNames.map((dsName) => (
            <label
              key={dsName}
              className="flex items-center gap-2 text-sm disabled:opacity-50"
              style={allDatasets ? { opacity: 0.5 } : undefined}
            >
              <input
                type="checkbox"
                disabled={allDatasets}
                checked={allDatasets || selectedDatasets.has(dsName)}
                onChange={() => toggleDataset(dsName)}
              />
              <code className="text-xs">{dsName}</code>
            </label>
          ))}
        </div>
        <label className="flex items-center gap-2 text-sm mt-2">
          <input type="checkbox" checked={allowSql} onChange={(e) => setAllowSql(e.target.checked)} />
          Allow raw SQL queries (sql)
        </label>
      </div>
      <div className="flex items-center gap-3">
        <button type="submit" disabled={create.isPending} className="px-3 py-2 rounded bg-blue-600 text-white text-sm">
          Create
        </button>
      </div>
    </form>
  );
}
