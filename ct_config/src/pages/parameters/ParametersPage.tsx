import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Plus, RefreshCw, Trash2 } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { Badge } from '../../components/common/Badge';
import { Select } from '../../components/common/Select';
import { Input } from '../../components/common/Input';
import { DataTable } from '../../components/common/DataTable';
import type { Column } from '../../components/common/DataTable';
import { ConfirmDialog } from '../../components/common/ConfirmDialog';
import { ApiError } from '../../api/client';
import { parametersApi, type Parameter, type ParameterInput } from '../../api/parameters';
import { useNotificationStore } from '../../store/notifications';

const KEY = 'parameters';

function errorText(err: unknown): string {
  if (err instanceof ApiError) {
    const d = err.detail as unknown;
    if (typeof d === 'string') return d;
    if (d && typeof d === 'object' && 'message' in d) return String((d as { message: string }).message);
  }
  return err instanceof Error ? err.message : 'The parameter could not be saved.';
}

const EMPTY: ParameterInput = { key: '', value: '', facility_code: '', carrier_code: '', effective_from: '' };

/**
 * Operating parameters: shift times, tolerances, cut-offs and the amber / red levels the
 * status views judge by (ct_reporting.dv_parameter). One value per scope and effective
 * date; the value in force is the latest one on or before the day. A value cannot be
 * moved to another key, scope or date -- add a new one with its own date instead.
 */
export function ParametersPage() {
  const qc = useQueryClient();
  const addNotification = useNotificationStore((s) => s.addNotification);
  const keysQ = useQuery({ queryKey: [KEY, 'keys'], queryFn: parametersApi.keys, staleTime: 300_000 });
  const listQ = useQuery({ queryKey: [KEY, 'list'], queryFn: parametersApi.list });
  const [form, setForm] = useState<ParameterInput>(EMPTY);
  const [editing, setEditing] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<Parameter | null>(null);
  const [error, setError] = useState<string | null>(null);

  const keys = keysQ.data ?? [];
  const byKey = useMemo(() => Object.fromEntries(keys.map((k) => [k.key, k])), [keys]);
  const rows = listQ.data ?? [];
  const pending = rows.filter((r) => !r.synced_at).length;
  const spec = byKey[form.key];
  const invalidate = () => qc.invalidateQueries({ queryKey: [KEY, 'list'] });

  const save = useMutation({
    mutationFn: (data: ParameterInput) => editing ? parametersApi.update(editing, data) : parametersApi.create(data),
    onSuccess: (r) => {
      invalidate();
      setForm(EMPTY); setEditing(null); setError(null);
      addNotification(r.sync.status === 'synced'
        ? { type: 'success', message: 'Parameter saved.' }
        : { type: 'error', message: `Saved, but not yet in ClickHouse: ${r.sync.error ?? 'pending'}`, duration: 10000 });
    },
    onError: (e) => setError(errorText(e)),
  });
  const remove = useMutation({
    mutationFn: (id: string) => parametersApi.remove(id),
    onSuccess: () => { invalidate(); setDeleting(null); addNotification({ type: 'success', message: 'Parameter deleted.' }); },
  });
  const resync = useMutation({
    mutationFn: parametersApi.resync,
    onSuccess: (r) => {
      invalidate();
      addNotification(r.error ? { type: 'error', message: `Resync failed: ${r.error}` }
        : { type: 'success', message: `${r.pushed} parameter(s) sent to ClickHouse.` });
    },
  });

  function edit(p: Parameter) {
    setEditing(p.id);
    setError(null);
    setForm({ key: p.key, value: p.value, facility_code: p.facility_code, carrier_code: p.carrier_code,
      effective_from: p.effective_from, notes: p.notes ?? '' });
  }

  function submit() {
    setError(null);
    save.mutate({ ...form, effective_from: form.effective_from || undefined });
  }

  const columns: Column<Parameter>[] = [
    {
      key: 'key', header: 'Parameter',
      render: (p) => (
        <span style={{ color: 'var(--c-text)' }}>
          {byKey[p.key]?.label ?? p.key}
          <span style={{ color: 'var(--c-text-muted)', fontSize: 11 }}> · {p.key}</span>
        </span>
      ),
    },
    {
      key: 'value', header: 'Value',
      render: (p) => (
        <span style={{ color: 'var(--c-text)', fontVariantNumeric: 'tabular-nums' }}>
          {p.value} <span style={{ color: 'var(--c-text-muted)', fontSize: 11 }}>{byKey[p.key]?.unit === 'time' ? '' : byKey[p.key]?.unit}</span>
        </span>
      ),
    },
    {
      key: 'scope', header: 'Applies to',
      render: (p) => (
        <span style={{ color: 'var(--c-text-secondary)' }}>
          {p.facility_code ? `Facility ${p.facility_code}` : 'Every facility'}
          {p.carrier_code ? ` · ${p.carrier_code}` : ''}
        </span>
      ),
    },
    { key: 'from', header: 'From', render: (p) => <span style={{ color: 'var(--c-text)' }}>{p.effective_from}</span> },
    {
      key: 'updated', header: 'Updated',
      render: (p) => <span style={{ color: 'var(--c-text-muted)', fontSize: 12 }}>{p.updated_by ?? ''}</span>,
    },
    {
      key: 'sync', header: 'ClickHouse',
      render: (p) => p.synced_at ? <Badge variant="success">synced</Badge> : <Badge variant="warning">pending</Badge>,
    },
    {
      key: 'actions', header: '',
      render: (p) => (
        <button type="button" aria-label={`Delete ${p.key}`} onClick={(e) => { e.stopPropagation(); setDeleting(p); }}
          style={{ border: 'none', background: 'transparent', color: 'var(--c-text-muted)', cursor: 'pointer' }}>
          <Trash2 style={{ width: 14, height: 14 }} />
        </button>
      ),
    },
  ];

  return (
    <div>
      <PageHeader
        title="Parameters"
        description="Shift times, tolerances, cut-offs and the amber / red levels the status views and AI question cards judge by (ct_reporting.dv_parameter)."
        actions={pending > 0 ? (
          <Button variant="secondary" onClick={() => resync.mutate()} loading={resync.isPending}>
            <RefreshCw style={{ width: 15, height: 15 }} />Resync {pending}
          </Button>
        ) : undefined}
      />

      <div style={{ padding: 14, borderRadius: 10, border: '1px solid var(--c-border)', marginBottom: 14 }}>
        <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 10, color: 'var(--c-text)' }}>
          {editing ? 'Edit value' : 'Add a value'}
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: 10 }}>
          <Select label="Parameter" aria-label="Parameter" value={form.key} placeholder="Choose…" disabled={!!editing}
            onChange={(e) => setForm({ ...form, key: e.target.value })}
            options={keys.map((k) => ({ value: k.key, label: k.label }))} />
          <Input label={spec ? `Value (${spec.kind === 'time' ? 'HH:MM' : spec.unit})` : 'Value'} aria-label="Value"
            value={form.value} onChange={(e) => setForm({ ...form, value: e.target.value })} />
          <Input label="Facility (blank = every)" aria-label="Facility" value={form.facility_code} disabled={!!editing}
            onChange={(e) => setForm({ ...form, facility_code: e.target.value })} />
          {spec?.per_carrier && (
            <Input label="Carrier (blank = every)" aria-label="Carrier" value={form.carrier_code} disabled={!!editing}
              onChange={(e) => setForm({ ...form, carrier_code: e.target.value })} />
          )}
          <Input label="Effective from" aria-label="Effective from" type="date" value={form.effective_from ?? ''}
            disabled={!!editing} onChange={(e) => setForm({ ...form, effective_from: e.target.value })} />
        </div>
        {spec && <p style={{ fontSize: 12, color: 'var(--c-text-muted)', margin: '8px 0 0' }}>{spec.description}</p>}
        {error && <p role="alert" style={{ fontSize: 12.5, color: '#b91c1c', margin: '8px 0 0' }}>{error}</p>}
        <div className="flex items-center" style={{ gap: 8, marginTop: 10 }}>
          <Button onClick={submit} loading={save.isPending} disabled={!form.key || !form.value.trim()}>
            <Plus style={{ width: 15, height: 15 }} />{editing ? 'Save' : 'Add'}
          </Button>
          {editing && <Button variant="ghost" onClick={() => { setEditing(null); setForm(EMPTY); setError(null); }}>Cancel</Button>}
        </div>
      </div>

      <DataTable
        columns={columns}
        data={rows}
        keyExtractor={(p) => p.id}
        onRowClick={edit}
        loading={listQ.isLoading}
        emptyTitle="No parameters"
        emptyDescription="Add a shift time, a tolerance or an amber / red level above."
      />

      <ConfirmDialog
        open={!!deleting}
        onClose={() => setDeleting(null)}
        onConfirm={() => deleting && remove.mutate(deleting.id)}
        title="Delete parameter"
        message={deleting ? `Delete ${byKey[deleting.key]?.label ?? deleting.key} from ${deleting.effective_from}? Views fall back to the value before it, or to none.` : ''}
        confirmLabel="Delete"
        variant="danger"
        loading={remove.isPending}
      />
    </div>
  );
}
