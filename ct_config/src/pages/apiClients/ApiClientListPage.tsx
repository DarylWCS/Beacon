import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useApiClients, useRevokeApiClient, useUpdateApiClient } from '../../hooks/useApiClients';
import { useOdataInfo } from '../../hooks/useOdata';
import { formatScopes, hasOdata, powerBiTemplate } from '../../components/apiClients/scopes';
import type { ApiClient } from '../../types/apiClient';

/** Copies the Power Query template for the OData feed; says so for two seconds. */
function CopyPowerBi({ url }: { url: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className="text-blue-600 text-xs"
      title="Copies the Power Query (M) for a measure table with this service's address filled in"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(powerBiTemplate(url));
          setCopied(true);
          setTimeout(() => setCopied(false), 2000);
        } catch {
          window.prompt('Copy the Power BI connection:', powerBiTemplate(url));
        }
      }}
    >
      {copied ? 'Copied!' : 'Copy Power BI connection'}
    </button>
  );
}

function statusLabel(c: ApiClient): 'Enabled' | 'Disabled' | 'Revoked' {
  if (c.revoked_at) return 'Revoked';
  return c.enabled ? 'Enabled' : 'Disabled';
}

export function ApiClientListPage() {
  const { data: clients = [], isLoading } = useApiClients();
  const update = useUpdateApiClient();
  const revoke = useRevokeApiClient();
  const { data: odataInfo } = useOdataInfo();

  if (isLoading) return <div className="p-6">Loading…</div>;

  return (
    <div className="p-6">
      <div className="flex items-center justify-between mb-4">
        <h1 className="text-xl font-semibold">API Clients</h1>
        <Link to="/api-clients/new" className="px-3 py-2 rounded bg-blue-600 text-white text-sm">
          New API Client
        </Link>
      </div>
      {odataInfo && (
        <div className="mb-4 p-3 rounded border bg-gray-50 text-sm text-gray-600">
          OData feed for Power BI and Excel: <code className="text-xs">{odataInfo.public_url}</code>.
          Sign in with Basic: user name = the client&apos;s name, password = its key. Clients with OData
          scopes can copy a ready-made Power Query below.
        </div>
      )}
      <table className="w-full text-sm border-collapse">
        <thead>
          <tr className="text-left border-b">
            <th className="py-2">Name</th>
            <th>Key prefix</th>
            <th>Scopes</th>
            <th>Rate/min</th>
            <th>Max rows</th>
            <th>Last used</th>
            <th>Status</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {clients.map((c) => {
            const status = statusLabel(c);
            const revoked = status === 'Revoked';
            return (
              <tr key={c.id} className="border-b hover:bg-gray-50">
                <td className="py-2">
                  <Link className="text-blue-600" to={`/api-clients/${c.id}`}>{c.name}</Link>
                </td>
                <td><code className="text-xs">{c.key_prefix}</code></td>
                <td className="text-gray-500">
                  {formatScopes(c.scopes)}
                  {hasOdata(c.scopes) && odataInfo && !revoked && (
                    <div><CopyPowerBi url={odataInfo.public_url} /></div>
                  )}
                </td>
                <td>{c.rate_limit_per_min}</td>
                <td>{c.max_result_rows.toLocaleString()}</td>
                <td className="text-gray-500">
                  {c.last_used_at ? new Date(c.last_used_at).toLocaleString() : 'Never'}
                </td>
                <td>
                  <span
                    className={
                      status === 'Enabled'
                        ? 'text-green-600'
                        : status === 'Revoked'
                          ? 'text-red-600'
                          : 'text-gray-500'
                    }
                  >
                    {status}
                  </span>
                </td>
                <td>
                  <div className="flex items-center gap-3">
                    <button
                      className="text-blue-600 text-xs disabled:text-gray-300 disabled:cursor-not-allowed"
                      disabled={revoked || update.isPending}
                      onClick={() =>
                        update.mutate(
                          { id: c.id, data: { enabled: !c.enabled } },
                          { onError: (e) => alert(String(e)) },
                        )
                      }
                    >
                      {c.enabled ? 'Disable' : 'Enable'}
                    </button>
                    <button
                      className="text-red-600 text-xs disabled:text-gray-300 disabled:cursor-not-allowed"
                      disabled={revoked || revoke.isPending}
                      onClick={() => {
                        if (window.confirm('Revoke this key? Clients using it will get 401s within a minute.')) {
                          revoke.mutate(c.id, { onError: (e) => alert(String(e)) });
                        }
                      }}
                    >
                      Revoke
                    </button>
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
