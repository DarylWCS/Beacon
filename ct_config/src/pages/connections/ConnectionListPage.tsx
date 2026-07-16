import { Link } from 'react-router-dom';
import { useConnections, useDeleteConnection } from '../../hooks/useConnections';
import {
  useEventClickhouseConnection,
  useSetEventClickhouseConnection,
} from '../../hooks/useEventClickhouseConnection';

function EventStoragePanel() {
  const { data: connections = [] } = useConnections();
  const { data: current } = useEventClickhouseConnection();
  const setConn = useSetEventClickhouseConnection();

  const chOptions = connections.filter((c) => c.conn_type === 'clickhouse' && c.enabled);
  const value = current?.connection_id ?? '';

  return (
    <div className="mb-6 p-4 rounded border bg-gray-50">
      <div className="font-medium mb-1">Event storage (ClickHouse)</div>
      <div className="text-sm text-gray-600 mb-2">
        The connection where event tables are written and read. Empty = local default (env).
      </div>
      <select
        className="border rounded px-2 py-1 text-sm"
        value={value}
        onChange={(e) =>
          setConn.mutate(e.target.value || null, { onError: (err) => alert(String(err)) })
        }
      >
        <option value="">Using local default (env)</option>
        {chOptions.map((c) => (
          <option key={c.id} value={c.id}>{c.name}</option>
        ))}
      </select>
      {setConn.isSuccess && (
        <div className="text-xs text-amber-700 mt-2">
          Restart the event-store and writer for this to take effect
          (docker compose restart ct-event-store-clickhouse ct-writer).
        </div>
      )}
    </div>
  );
}

export function ConnectionListPage() {
  const { data: connections = [], isLoading } = useConnections();
  const del = useDeleteConnection();

  if (isLoading) return <div className="p-6">Loading…</div>;

  return (
    <div className="p-6">
      <div className="flex items-center justify-between mb-4">
        <h1 className="text-xl font-semibold">Connections</h1>
        <Link to="/connections/new" className="px-3 py-2 rounded bg-blue-600 text-white text-sm">
          New Connection
        </Link>
      </div>
      <EventStoragePanel />
      <table className="w-full text-sm border-collapse">
        <thead>
          <tr className="text-left border-b">
            <th className="py-2">Name</th><th>Type</th><th>Summary</th><th>Enabled</th><th></th>
          </tr>
        </thead>
        <tbody>
          {connections.map((c) => (
            <tr key={c.id} className="border-b hover:bg-gray-50">
              <td className="py-2"><Link className="text-blue-600" to={`/connections/${c.id}`}>{c.name}</Link></td>
              <td><span className="px-2 py-0.5 rounded bg-gray-100 text-xs">{c.conn_type}</span></td>
              <td className="text-gray-500">{String(c.params.host ?? c.params.instance ?? c.params.account ?? '')}</td>
              <td>{c.enabled ? 'Yes' : 'No'}</td>
              <td>
                <button
                  className="text-red-600 text-xs"
                  onClick={() => {
                    if (confirm(`Delete connection ${c.name}?`)) {
                      del.mutate(c.id, { onError: (e) => alert(String(e)) });
                    }
                  }}
                >Delete</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
