import { useMemo, useState } from 'react';
import {
  useDeleteOdataView, useOdataCandidates, useOdataViews, usePutOdataView, useSeedOdataDetail,
} from '../../hooks/useOdata';
import type { OdataKind, OdataView } from '../../types/odata';

const KINDS: OdataKind[] = ['dimension', 'fact', 'detail'];

const KIND_HELP: Record<OdataKind, string> = {
  dimension: 'read whole; comes with the Measures scope',
  fact: 'a dv_ view that is really a fact table; read a date window at a time',
  detail: 'an rv_ replica table; read a date window at a time',
};

/** One row being edited (or a view being set up for the first time). */
function EditRow({ initial, dateColumns, onDone }: {
  initial: OdataView;
  dateColumns: string[] | undefined;
  onDone: () => void;
}) {
  const put = usePutOdataView();
  const [kind, setKind] = useState<OdataKind>(initial.kind);
  const [dateColumn, setDateColumn] = useState(initial.date_column ?? '');
  const [keys, setKeys] = useState((initial.key_columns ?? []).join(', '));
  const [enabled, setEnabled] = useState(initial.enabled);
  const isRv = initial.view.startsWith('rv_');
  const columns = dateColumns ?? (initial.date_column ? [initial.date_column] : []);

  function save() {
    const key_columns = keys.split(',').map((k) => k.trim()).filter(Boolean);
    put.mutate(
      {
        view: initial.view,
        data: {
          kind,
          date_column: kind === 'dimension' ? null : dateColumn || null,
          key_columns: key_columns.length ? key_columns : null,
          enabled,
        },
      },
      { onSuccess: onDone },
    );
  }

  return (
    <tr className="border-b bg-blue-50/40 align-top">
      <td className="py-2"><code className="text-xs">{initial.view}</code></td>
      <td>
        <select className="border rounded px-1 py-0.5 text-sm" value={kind} disabled={isRv}
                onChange={(e) => setKind(e.target.value as OdataKind)}>
          {KINDS.filter((k) => !isRv || k === 'detail').map((k) => <option key={k} value={k}>{k}</option>)}
        </select>
        <div className="text-xs text-gray-500 mt-1 max-w-48">{KIND_HELP[kind]}</div>
      </td>
      <td>
        {kind === 'dimension' ? <span className="text-gray-400">—</span> : (
          <select className="border rounded px-1 py-0.5 text-sm" value={dateColumn}
                  onChange={(e) => setDateColumn(e.target.value)}>
            <option value="">choose…</option>
            {columns.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        )}
        {dateColumns === undefined && kind !== 'dimension' && (
          <div className="text-xs text-gray-500 mt-1">Loading columns…</div>
        )}
      </td>
      <td>
        <input className="border rounded px-1 py-0.5 text-xs w-64 font-mono" value={keys}
               placeholder={isRv ? 'blank = the table\'s sorting key' : 'tenant_id, …'}
               onChange={(e) => setKeys(e.target.value)} />
      </td>
      <td><input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} /></td>
      <td>
        <div className="flex items-center gap-3">
          <button className="text-blue-600 text-xs" disabled={put.isPending} onClick={save}>Save</button>
          <button className="text-gray-600 text-xs" onClick={onDone}>Cancel</button>
        </div>
        {put.error && <div className="text-xs text-red-600 mt-1 max-w-56">{String(put.error.message)}</div>}
      </td>
    </tr>
  );
}

export function OdataViewsPage() {
  const { data: views = [], isLoading } = useOdataViews();
  const [editing, setEditing] = useState<string | null>(null);
  const [showNew, setShowNew] = useState(false);
  const { data: candidates, error: candidatesError } = useOdataCandidates(editing !== null || showNew);
  const seed = useSeedOdataDetail();
  const del = useDeleteOdataView();
  const [kindFilter, setKindFilter] = useState<'' | OdataKind>('');
  const [stateFilter, setStateFilter] = useState<'' | 'enabled' | 'disabled'>('');
  const [search, setSearch] = useState('');

  const dateColumnsOf = useMemo(() => {
    const m = new Map<string, string[]>();
    for (const c of candidates ?? []) m.set(c.view, c.date_columns);
    return m;
  }, [candidates]);

  const shown = views.filter((v) =>
    (!kindFilter || v.kind === kindFilter)
    && (!stateFilter || (stateFilter === 'enabled') === v.enabled)
    && (!search || v.view.includes(search.toLowerCase())));
  const unconfigured = (candidates ?? []).filter((c) => !c.configured);
  const counts = { enabled: views.filter((v) => v.enabled).length, total: views.length };

  if (isLoading) return <div className="p-6">Loading…</div>;

  return (
    <div className="p-6">
      <div className="flex items-center justify-between mb-2">
        <h1 className="text-xl font-semibold">OData Views</h1>
        <button
          className="px-3 py-2 rounded border text-sm"
          disabled={seed.isPending}
          title="Adds a row for every rv_ view that has none. Rows you have edited are never changed."
          onClick={() => seed.mutate(undefined, { onError: (e) => alert(String(e)) })}
        >
          {seed.isPending ? 'Adding…' : 'Add new rv_ views'}
        </button>
      </div>
      <div className="text-sm text-gray-600 mb-4 max-w-3xl">
        Which <code className="text-xs">ct_reporting</code> views Power BI and Excel see through the OData API,
        and how. Measure tables (<code className="text-xs">kv_</code>) are always there for clients with the
        Measures scope. A view with no enabled row here is not served. Fact and detail views must be read a
        date window at a time, on the date column chosen here. {counts.enabled} of {counts.total} enabled;
        ct-odata picks changes up within a minute.
        {seed.data && <span className="text-green-700"> Added {seed.data.added} view(s), {seed.data.enabled} enabled.</span>}
      </div>
      <div className="flex items-center gap-3 mb-3 text-sm">
        <input className="border rounded px-2 py-1" placeholder="Search views" value={search}
               onChange={(e) => setSearch(e.target.value)} />
        <select className="border rounded px-2 py-1" value={kindFilter}
                onChange={(e) => setKindFilter(e.target.value as '' | OdataKind)}>
          <option value="">All kinds</option>
          {KINDS.map((k) => <option key={k} value={k}>{k}</option>)}
        </select>
        <select className="border rounded px-2 py-1" value={stateFilter}
                onChange={(e) => setStateFilter(e.target.value as '' | 'enabled' | 'disabled')}>
          <option value="">Enabled and disabled</option>
          <option value="enabled">Enabled</option>
          <option value="disabled">Disabled</option>
        </select>
        <span className="text-gray-500">{shown.length} shown</span>
      </div>
      {candidatesError && (
        <div className="text-sm text-amber-700 mb-2">
          Could not read the views&apos; columns from ClickHouse: {String(candidatesError.message)}
        </div>
      )}
      <table className="w-full text-sm border-collapse [&_td]:pr-4 [&_th]:pr-4">
        <thead>
          <tr className="text-left border-b">
            <th className="py-2">View</th><th>Kind</th><th>Date column</th><th>Key</th><th>Enabled</th><th></th>
          </tr>
        </thead>
        <tbody>
          {shown.map((v) => editing === v.view ? (
            <EditRow key={v.view} initial={v} dateColumns={dateColumnsOf.get(v.view)
              ?? (candidates ? [] : undefined)} onDone={() => setEditing(null)} />
          ) : (
            <tr key={v.view} className="border-b hover:bg-gray-50">
              <td className="py-2"><code className="text-xs">{v.view}</code></td>
              <td>{v.kind}</td>
              <td>{v.date_column ?? <span className="text-gray-400">{v.kind === 'dimension' ? '—' : 'not set'}</span>}</td>
              <td className="text-xs text-gray-500 font-mono">
                {v.key_columns?.join(', ') ?? (v.view.startsWith('rv_') ? 'sorting key' : '—')}
              </td>
              <td className={v.enabled ? 'text-green-600' : 'text-gray-500'}>{v.enabled ? 'Yes' : 'No'}</td>
              <td>
                <div className="flex items-center gap-3">
                  <button className="text-blue-600 text-xs" onClick={() => setEditing(v.view)}>Edit</button>
                  <button
                    className="text-red-600 text-xs"
                    onClick={() => {
                      if (confirm(`Remove ${v.view} from OData? Power BI reports using it will stop refreshing.`)) {
                        del.mutate(v.view, { onError: (e) => alert(String(e)) });
                      }
                    }}
                  >Remove</button>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <div className="mt-6">
        <button className="text-blue-600 text-sm" onClick={() => setShowNew((s) => !s)}>
          {showNew ? 'Hide' : 'Show'} ct_reporting views not set up for OData
        </button>
        {showNew && candidates && (
          <table className="w-full text-sm border-collapse mt-2 [&_td]:pr-4">
            <tbody>
              {unconfigured.length === 0 && (
                <tr><td className="py-2 text-gray-500">Every rv_ and dv_ view has a row.</td></tr>
              )}
              {unconfigured.map((c) => editing === c.view ? (
                <EditRow key={c.view} dateColumns={c.date_columns} onDone={() => setEditing(null)}
                         initial={{ view: c.view, kind: c.view.startsWith('rv_') ? 'detail' : 'dimension',
                                    date_column: null, key_columns: null, enabled: true }} />
              ) : (
                <tr key={c.view} className="border-b">
                  <td className="py-2"><code className="text-xs">{c.view}</code></td>
                  <td className="text-xs text-gray-500">{c.date_columns.join(', ') || 'no date columns'}</td>
                  <td><button className="text-blue-600 text-xs" onClick={() => setEditing(c.view)}>Set up</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
