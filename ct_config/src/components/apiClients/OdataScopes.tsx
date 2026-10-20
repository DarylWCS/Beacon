import { Link } from 'react-router-dom';
import { useOdataViews } from '../../hooks/useOdata';
import type { DetailMode, OdataScopeState } from './scopes';

/** ct-odata's scopes and settings: what Power BI / Excel see at /odata/v1. */
export function OdataScopes({ value, onChange }: {
  value: OdataScopeState;
  onChange: (next: OdataScopeState) => void;
}) {
  const { data: views = [] } = useOdataViews();
  const detailViews = views.filter((v) => v.enabled && v.kind !== 'dimension');

  function toggleView(name: string) {
    const next = new Set(value.detailViews);
    if (next.has(name)) next.delete(name);
    else next.add(name);
    onChange({ ...value, detailViews: next });
  }

  const radio = (mode: DetailMode, label: string) => (
    <label className="flex items-center gap-2 text-sm">
      <input type="radio" name="odata-detail" checked={value.detail === mode}
             onChange={() => onChange({ ...value, detail: mode })} />
      {label}
    </label>
  );

  return (
    <div className="space-y-3">
      <div>
        <label className="block text-sm font-medium mb-1">OData scopes (Power BI / Excel, /odata/v1)</label>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={value.measures}
                 onChange={(e) => onChange({ ...value, measures: e.target.checked })} />
          <span>
            Measures — every <code className="text-xs">kv_</code> measure table and its catalogue, status and thresholds
          </span>
        </label>
        <label className="flex items-center gap-2 text-sm"
               title={value.measures ? 'Measures need their dimensions, so they come with them' : undefined}
               style={value.measures ? { opacity: 0.6 } : undefined}>
          <input type="checkbox" disabled={value.measures} checked={value.measures || value.dimensions}
                 onChange={(e) => onChange({ ...value, dimensions: e.target.checked })} />
          <span>
            Dimensions — the <code className="text-xs">dv_</code> dimension views and{' '}
            <code className="text-xs">dv_calendar</code>
            {value.measures && <span className="text-xs text-gray-500"> (included with measures)</span>}
          </span>
        </label>
      </div>
      <div>
        <div className="text-sm mb-1">
          Detail views — fact and replica tables, read a date window at a time
        </div>
        <div className="pl-1 space-y-1">
          {radio('none', 'None')}
          {radio('all', 'All detail views (odata:detail:*)')}
          {radio('some', 'Chosen views')}
        </div>
        {value.detail === 'some' && (
          <div className="border rounded p-2 mt-2 max-h-56 overflow-y-auto space-y-1">
            {detailViews.length === 0 && (
              <div className="text-sm text-gray-500">
                No detail views are enabled. Set them up on <Link className="text-blue-600" to="/odata-views">OData Views</Link>.
              </div>
            )}
            {detailViews.map((v) => (
              <label key={v.view} className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={value.detailViews.has(v.view)} onChange={() => toggleView(v.view)} />
                <code className="text-xs">{v.view}</code>
                <span className="text-xs text-gray-500">
                  {v.kind}, {v.date_column ? `by ${v.date_column}` : 'read whole'}
                </span>
              </label>
            ))}
          </div>
        )}
      </div>
      <div className="grid grid-cols-2 gap-3">
        <div>
          <label className="block text-sm font-medium">OData page size (rows)</label>
          <input className="border rounded px-2 py-1 w-full" type="number" min={1} max={50000}
                 value={value.pageSize} onChange={(e) => onChange({ ...value, pageSize: Number(e.target.value) })} />
          <div className="text-xs text-gray-500 mt-1">Power BI follows the pages itself. At most 50,000.</div>
        </div>
        <div>
          <label className="block text-sm font-medium">Max date window (days)</label>
          <input className="border rounded px-2 py-1 w-full" type="number" min={1} max={3660}
                 value={value.windowDays} onChange={(e) => onChange({ ...value, windowDays: Number(e.target.value) })} />
          <div className="text-xs text-gray-500 mt-1">Widest date filter allowed on a detail view.</div>
        </div>
      </div>
    </div>
  );
}
