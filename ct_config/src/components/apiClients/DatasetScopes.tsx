import { useQuery } from '@tanstack/react-query';
import { apiClient } from '../../api/client';
import { useEvents } from '../../hooks/useEvents';
import type { DatasetScopeState } from './scopes';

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

/** ct-query's scopes: event datasets and raw SQL (/v1/ endpoints). */
export function DatasetScopes({ value, onChange }: {
  value: DatasetScopeState;
  onChange: (next: DatasetScopeState) => void;
}) {
  const { data: eventsResult } = useEvents();
  const { data: apiDatasets = [] } = useApiDatasets();

  const datasetNames: string[] = [];
  for (const et of eventsResult?.data ?? []) {
    const s = slug(et.name);
    datasetNames.push(`${s}_raw`);
    if (et.enable_current_table) datasetNames.push(`${s}_current`);
  }
  for (const ds of apiDatasets) {
    if (!datasetNames.includes(ds.name)) datasetNames.push(ds.name);
  }

  function toggle(name: string) {
    const selected = new Set(value.selected);
    if (selected.has(name)) selected.delete(name);
    else selected.add(name);
    onChange({ ...value, selected });
  }

  return (
    <div>
      <label className="block text-sm font-medium mb-1">Query API scopes (ct-query, /v1/)</label>
      <label className="flex items-center gap-2 text-sm mb-2">
        <input type="checkbox" checked={value.all} onChange={(e) => onChange({ ...value, all: e.target.checked })} />
        All datasets (dataset:*)
      </label>
      <div className="border rounded p-2 max-h-64 overflow-y-auto space-y-1">
        {datasetNames.length === 0 && (
          <div className="text-sm text-gray-500">No datasets available.</div>
        )}
        {datasetNames.map((name) => (
          <label key={name} className="flex items-center gap-2 text-sm"
                 style={value.all ? { opacity: 0.5 } : undefined}>
            <input
              type="checkbox"
              disabled={value.all}
              checked={value.all || value.selected.has(name)}
              onChange={() => toggle(name)}
            />
            <code className="text-xs">{name}</code>
          </label>
        ))}
      </div>
      <label className="flex items-center gap-2 text-sm mt-2">
        <input type="checkbox" checked={value.sql} onChange={(e) => onChange({ ...value, sql: e.target.checked })} />
        Allow raw SQL queries (sql)
      </label>
    </div>
  );
}
