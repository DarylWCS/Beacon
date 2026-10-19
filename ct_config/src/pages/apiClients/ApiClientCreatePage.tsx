import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useCreateApiClient } from '../../hooks/useApiClients';
import { useOdataInfo } from '../../hooks/useOdata';
import { DatasetScopes } from '../../components/apiClients/DatasetScopes';
import { OdataScopes } from '../../components/apiClients/OdataScopes';
import {
  datasetStateFrom, hasOdata, odataStateFrom, toScopes,
  type DatasetScopeState, type OdataScopeState,
} from '../../components/apiClients/scopes';
import type { ApiClientCreated } from '../../types/apiClient';

export function ApiClientCreatePage() {
  const create = useCreateApiClient();
  const { data: odataInfo } = useOdataInfo();

  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [rateLimitPerMin, setRateLimitPerMin] = useState(120);
  const [maxResultRows, setMaxResultRows] = useState(100000);
  const [datasets, setDatasets] = useState<DatasetScopeState>(datasetStateFrom([]));
  const [odata, setOdata] = useState<OdataScopeState>(odataStateFrom([]));
  const [created, setCreated] = useState<ApiClientCreated | null>(null);
  const [copied, setCopied] = useState(false);

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    create.mutate(
      {
        name,
        description: description || undefined,
        scopes: toScopes(datasets, odata),
        rate_limit_per_min: rateLimitPerMin,
        max_result_rows: maxResultRows,
        odata_page_size: odata.pageSize,
        max_window_days: odata.windowDays,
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
        {hasOdata(created.scopes) && odataInfo && (
          <div className="text-sm text-gray-600 p-3 rounded border bg-gray-50">
            Power BI / Excel: <span className="font-medium">Get Data → OData feed</span>, URL{' '}
            <code className="text-xs">{odataInfo.public_url}</code>, sign in with <span className="font-medium">Basic</span>:
            user name <code className="text-xs">{created.name}</code>, password = the key above.
          </div>
        )}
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
        <div className="text-xs text-gray-500 mt-1">Power BI and Excel use this as the user name.</div>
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
        <div className="text-xs text-gray-500 mt-1">OData counts each page; use 600 or more for Power BI.</div>
      </div>
      <div>
        <label className="block text-sm font-medium">Max result rows (query API)</label>
        <input
          className="border rounded px-2 py-1 w-full"
          type="number"
          min={1}
          value={maxResultRows}
          onChange={(e) => setMaxResultRows(Number(e.target.value))}
        />
      </div>
      <DatasetScopes value={datasets} onChange={setDatasets} />
      <OdataScopes value={odata} onChange={setOdata} />
      <div className="flex items-center gap-3">
        <button type="submit" disabled={create.isPending} className="px-3 py-2 rounded bg-blue-600 text-white text-sm">
          Create
        </button>
      </div>
    </form>
  );
}
