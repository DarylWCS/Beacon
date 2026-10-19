import { Link } from 'react-router-dom';
import { useConnections, useDeleteConnection } from '../../hooks/useConnections';
import {
  useEventClickhouseConnection,
  useSetEventClickhouseConnection,
} from '../../hooks/useEventClickhouseConnection';
import {
  useCdcSourceConnection,
  useOdataClickhouseConnection,
  useQueryClickhouseConnection,
  useSetCdcSourceConnection,
  useSetOdataClickhouseConnection,
  useSetQueryClickhouseConnection,
} from '../../hooks/useConnectionRoles';

/** One "which connection does this job use?" row. */
function RolePanel({
  title, help, connType, value, onChange, restartHint, saved,
  unsetLabel = 'Not set — using the value in docker-compose',
}: {
  title: string;
  help: string;
  connType: 'clickhouse' | 'db2';
  value: string;
  onChange: (id: string | null) => void;
  restartHint: string;
  saved: boolean;
  unsetLabel?: string;
}) {
  const { data: connections = [] } = useConnections();
  const options = connections.filter((c) => c.conn_type === connType && c.enabled);

  return (
    <div className="mb-4 p-4 rounded border bg-gray-50">
      <div className="font-medium mb-1">{title}</div>
      <div className="text-sm text-gray-600 mb-2">{help}</div>
      <select
        className="border rounded px-2 py-1 text-sm"
        value={value}
        onChange={(e) => onChange(e.target.value || null)}
      >
        <option value="">{unsetLabel}</option>
        {options.map((c) => (
          <option key={c.id} value={c.id}>{c.name}</option>
        ))}
      </select>
      {options.length === 0 && (
        <div className="text-xs text-gray-500 mt-2">
          No enabled {connType} connections yet — add one below first.
        </div>
      )}
      {saved && <div className="text-xs text-amber-700 mt-2">{restartHint}</div>}
    </div>
  );
}

function QueryApiPanel() {
  const { data: current } = useQueryClickhouseConnection();
  const set = useSetQueryClickhouseConnection();
  return (
    <RolePanel
      title="Query API (ClickHouse)"
      help="The connection ct-query reads for external BI and simulation clients. When not set it follows Event storage above."
      connType="clickhouse"
      value={current?.connection_id ?? ''}
      onChange={(id) => set.mutate(id, { onError: (err) => alert(String(err)) })}
      restartHint="Restart the query API for this to take effect (docker compose restart ct-query)."
      saved={set.isSuccess}
    />
  );
}

function OdataPanel() {
  const { data: current } = useOdataClickhouseConnection();
  const set = useSetOdataClickhouseConnection();
  return (
    <RolePanel
      title="OData API (ClickHouse)"
      help="The connection ct-odata reads for Power BI and Excel. It must sign in as a reader registered to one tenant (for example ct_odata_reader, registered with PUT /api/v1/tenants/readers/ct_odata_reader) — never default, which reads every tenant. There is no fallback: when not set, the OData API serves no data."
      connType="clickhouse"
      value={current?.connection_id ?? ''}
      onChange={(id) => set.mutate(id, { onError: (err) => alert(String(err)) })}
      restartHint="ct-odata picks this up within a minute; no restart needed."
      saved={set.isSuccess}
      unsetLabel="Not set — the OData API serves no data"
    />
  );
}

function CdcSourcePanel() {
  const { data: current } = useCdcSourceConnection();
  const set = useSetCdcSourceConnection();
  return (
    <RolePanel
      title="CDC source (DB2)"
      help="The DB2 database the CDC service polls for changes. This is the source of every replica table."
      connType="db2"
      value={current?.connection_id ?? ''}
      onChange={(id) => set.mutate(id, { onError: (err) => alert(String(err)) })}
      restartHint="Restart the CDC service for this to take effect (docker compose restart cdc-service)."
      saved={set.isSuccess}
    />
  );
}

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
      <QueryApiPanel />
      <OdataPanel />
      <CdcSourcePanel />
      <table className="w-full text-sm border-collapse">
        <thead>
          <tr className="text-left border-b">
            <th className="py-2">Name</th><th>Type</th><th>Summary</th><th>Enabled</th><th></th>
          </tr>
        </thead>
        <tbody>
          {connections.map((c) => (
            <tr key={c.id} className="border-b hover:bg-gray-50">
              <td className="py-2">
                <Link className="text-blue-600" to={`/connections/${c.id}`}>{c.name}</Link>
                {c.secrets_readable === false && (
                  <span
                    className="ml-2 px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 text-xs"
                    title="The stored password can no longer be read. Open this connection and enter it again."
                  >password unreadable</span>
                )}
              </td>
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
