import { useState } from 'react';
import { CONNECTION_SPEC } from '../../lib/connectionSpec';
import type { Connection, ConnType } from '../../types/connection';
import { batchControlApi } from '../../api/batchControl';

interface Props {
  initial?: Connection;
  onSubmit: (payload: { name: string; description?: string; conn_type: ConnType; enabled: boolean; fields: Record<string, unknown> }) => void;
  submitting?: boolean;
}

const TYPES: ConnType[] = ['db2', 'postgres', 'clickhouse', 'snowflake', 'csv'];

export function ConnectionForm({ initial, onSubmit, submitting }: Props) {
  const [name, setName] = useState(initial?.name ?? '');
  const [description, setDescription] = useState(initial?.description ?? '');
  const [connType, setConnType] = useState<ConnType>(initial?.conn_type ?? 'db2');
  const [enabled, setEnabled] = useState(initial?.enabled ?? true);
  const [fields, setFields] = useState<Record<string, unknown>>(() => ({ ...(initial?.params ?? {}) }));
  const [testResult, setTestResult] = useState<{ ok: boolean; detail: string } | null>(null);

  const spec = CONNECTION_SPEC[connType];

  function setField(k: string, v: unknown) {
    setFields((f) => ({ ...f, [k]: v }));
  }

  async function handleTest() {
    setTestResult(null);
    const params: Record<string, unknown> = {};
    const secrets: Record<string, unknown> = {};
    for (const fd of spec) {
      const val = fields[fd.name];
      // Checkboxes must always be sent as an explicit boolean, else an
      // untouched (undefined) box would be dropped and the backend would guess.
      if (fd.type === 'checkbox') { params[fd.name] = !!val; continue; }
      if (val === undefined || val === '') continue;
      (fd.secret ? secrets : params)[fd.name] = val;
    }
    try {
      const payload = initial ? { connection_id: initial.id } : { conn_type: connType, params, secrets };
      setTestResult(await batchControlApi.testConnection(payload));
    } catch (e) {
      setTestResult({ ok: false, detail: String(e) });
    }
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const out: Record<string, unknown> = {};
    for (const fd of spec) {
      const v = fields[fd.name];
      // Checkboxes: always persist an explicit boolean (an unchecked box would
      // otherwise be undefined and dropped, letting the backend default it).
      if (fd.type === 'checkbox') { out[fd.name] = !!v; continue; }
      // Skip empties: for secrets this preserves the stored value on PATCH; for
      // number/text fields it avoids persisting '' (e.g. a cleared port, which
      // would otherwise crash int() at run time — see conn_config._as_int).
      if (v === undefined || v === '') continue;
      out[fd.name] = v;
    }
    onSubmit({ name, description, conn_type: connType, enabled, fields: out });
  }

  return (
    <form onSubmit={handleSubmit} className="p-6 max-w-xl space-y-4">
      <div>
        <label className="block text-sm font-medium">Name</label>
        <input
          className="border rounded px-2 py-1 w-full disabled:bg-gray-100 disabled:text-gray-500"
          value={name}
          onChange={(e) => setName(e.target.value)}
          disabled={!!initial}
          title={initial ? 'Connection name is immutable; create a new connection to rename.' : undefined}
          required
        />
      </div>
      <div>
        <label className="block text-sm font-medium">Description</label>
        <textarea className="border rounded px-2 py-1 w-full" rows={2} value={description} onChange={(e) => setDescription(e.target.value)} />
      </div>
      <div>
        <label className="block text-sm font-medium">Type</label>
        <select
          className="border rounded px-2 py-1 w-full"
          value={connType}
          disabled={!!initial}
          onChange={(e) => { setConnType(e.target.value as ConnType); setFields({}); }}
        >
          {TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
        </select>
      </div>
      {spec.map((fd) => (
        <div key={fd.name}>
          <label className="block text-sm font-medium">{fd.label}</label>
          {fd.type === 'checkbox' ? (
            <input type="checkbox" checked={!!fields[fd.name]} onChange={(e) => setField(fd.name, e.target.checked)} />
          ) : (
            <input
              className="border rounded px-2 py-1 w-full"
              type={fd.secret ? 'password' : (fd.type === 'number' ? 'number' : 'text')}
              placeholder={fd.secret && initial?.has_secret?.[fd.name] ? '•••• (set — leave blank to keep)' : ''}
              value={(fields[fd.name] as string) ?? ''}
              onChange={(e) => setField(fd.name, e.target.value)}
            />
          )}
        </div>
      ))}
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} /> Enabled
      </label>
      <div className="flex items-center gap-3">
        <button type="submit" disabled={submitting} className="px-3 py-2 rounded bg-blue-600 text-white text-sm">Save</button>
        <button type="button" onClick={handleTest} className="px-3 py-2 rounded border text-sm">Test connection</button>
        {testResult && (
          <span className={testResult.ok ? 'text-green-600 text-sm' : 'text-red-600 text-sm'}>
            {testResult.ok ? '✓ ' : '✗ '}{testResult.detail}
          </span>
        )}
      </div>
    </form>
  );
}
