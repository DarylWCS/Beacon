import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useApiClients, useUpdateApiClient } from '../../hooks/useApiClients';
import { DatasetScopes } from '../../components/apiClients/DatasetScopes';
import { OdataScopes } from '../../components/apiClients/OdataScopes';
import {
  datasetStateFrom, odataStateFrom, toScopes,
  type DatasetScopeState, type OdataScopeState,
} from '../../components/apiClients/scopes';

/** Change a client's scopes and limits. The key itself cannot be shown again or changed:
 *  revoke the client and make a new one for that. */
export function ApiClientEditPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { data: clients = [], isLoading } = useApiClients();
  const update = useUpdateApiClient();
  const client = clients.find((c) => c.id === id);

  const [description, setDescription] = useState('');
  const [rateLimitPerMin, setRateLimitPerMin] = useState(120);
  const [maxResultRows, setMaxResultRows] = useState(100000);
  const [datasets, setDatasets] = useState<DatasetScopeState>(datasetStateFrom([]));
  const [odata, setOdata] = useState<OdataScopeState>(odataStateFrom([]));

  useEffect(() => {
    if (!client) return;
    setDescription(client.description ?? '');
    setRateLimitPerMin(client.rate_limit_per_min);
    setMaxResultRows(client.max_result_rows);
    setDatasets(datasetStateFrom(client.scopes));
    setOdata(odataStateFrom(client.scopes, client.odata_page_size, client.max_window_days));
  }, [client]);

  if (isLoading) return <div className="p-6">Loading…</div>;
  if (!client) return <div className="p-6">API client not found. <Link className="text-blue-600" to="/api-clients">Back</Link></div>;
  const revoked = client.revoked_at !== null;

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    update.mutate(
      {
        id: client!.id,
        data: {
          description,
          scopes: toScopes(datasets, odata),
          rate_limit_per_min: rateLimitPerMin,
          max_result_rows: maxResultRows,
          odata_page_size: odata.pageSize,
          max_window_days: odata.windowDays,
        },
      },
      { onSuccess: () => navigate('/api-clients'), onError: (err) => alert(String(err)) },
    );
  }

  return (
    <form onSubmit={handleSubmit} className="p-6 max-w-xl space-y-4">
      <h1 className="text-xl font-semibold">API Client: {client.name}</h1>
      <div className="text-sm text-gray-600">
        Key prefix <code className="text-xs">{client.key_prefix}</code>. Changes reach the APIs within a minute.
        {revoked && <span className="text-red-600"> This client is revoked and cannot be used.</span>}
      </div>
      <div>
        <label className="block text-sm font-medium">Description</label>
        <textarea className="border rounded px-2 py-1 w-full" rows={2} value={description}
                  onChange={(e) => setDescription(e.target.value)} />
      </div>
      <div>
        <label className="block text-sm font-medium">Rate limit (requests / min)</label>
        <input className="border rounded px-2 py-1 w-full" type="number" min={1} value={rateLimitPerMin}
               onChange={(e) => setRateLimitPerMin(Number(e.target.value))} />
        <div className="text-xs text-gray-500 mt-1">OData counts each page; use 600 or more for Power BI.</div>
      </div>
      <div>
        <label className="block text-sm font-medium">Max result rows (query API)</label>
        <input className="border rounded px-2 py-1 w-full" type="number" min={1} value={maxResultRows}
               onChange={(e) => setMaxResultRows(Number(e.target.value))} />
      </div>
      <DatasetScopes value={datasets} onChange={setDatasets} />
      <OdataScopes value={odata} onChange={setOdata} />
      <div className="flex items-center gap-3">
        <button type="submit" disabled={update.isPending || revoked}
                className="px-3 py-2 rounded bg-blue-600 text-white text-sm disabled:opacity-50">
          Save
        </button>
        <Link to="/api-clients" className="text-sm text-gray-600">Cancel</Link>
      </div>
    </form>
  );
}
