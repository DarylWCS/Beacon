import { Link } from 'react-router-dom';
import { useConnections, useDeleteConnection } from '../../hooks/useConnections';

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
