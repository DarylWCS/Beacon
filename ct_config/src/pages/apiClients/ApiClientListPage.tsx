import { Link } from 'react-router-dom';
import { useApiClients, useRevokeApiClient, useUpdateApiClient } from '../../hooks/useApiClients';
import type { ApiClient } from '../../types/apiClient';

function formatScopes(scopes: string[]): string {
  if (scopes.length === 0) return '—';
  return scopes
    .map((s) => (s === 'dataset:*' ? 'all datasets' : s.startsWith('dataset:') ? s.slice('dataset:'.length) : s))
    .join(', ');
}

function statusLabel(c: ApiClient): 'Enabled' | 'Disabled' | 'Revoked' {
  if (c.revoked_at) return 'Revoked';
  return c.enabled ? 'Enabled' : 'Disabled';
}

export function ApiClientListPage() {
  const { data: clients = [], isLoading } = useApiClients();
  const update = useUpdateApiClient();
  const revoke = useRevokeApiClient();

  if (isLoading) return <div className="p-6">Loading…</div>;

  return (
    <div className="p-6">
      <div className="flex items-center justify-between mb-4">
        <h1 className="text-xl font-semibold">API Clients</h1>
        <Link to="/api-clients/new" className="px-3 py-2 rounded bg-blue-600 text-white text-sm">
          New API Client
        </Link>
      </div>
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
                <td className="py-2">{c.name}</td>
                <td><code className="text-xs">{c.key_prefix}</code></td>
                <td className="text-gray-500">{formatScopes(c.scopes)}</td>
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
