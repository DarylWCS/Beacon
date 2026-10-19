import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { Badge } from '../../components/common/Badge';
import { LoadingSpinner } from '../../components/common/LoadingSpinner';
import { schemaApi } from '../../api/schema';
import {
  useSchemaChange, useSchemaMutation, useSchemaObjects, useSchemaRun, useSchemaTargets, useShowCreate,
} from '../../hooks/useSchema';
import type {
  ChangeAction, ChangeEntry, ChangeEntryIn, EnvSql, SchemaEnvironment, ValidationProblem,
} from '../../types/schema';
import { Card, ChangeStatusBadge, CheckLog, SchemaTabs, WhoBar, objectHref } from './common';

const KINDS = ['view', 'dictionary', 'table', 'materialized_view', 'role', 'settings_profile', 'quota', 'grant', 'database'];
const DATABASES = ['ct_reporting', 'ct_master', 'ct_metric', 'ct_events', 'ct_plan', 'ct_admin', '_server'];
const ENVS: SchemaEnvironment[] = ['development', 'test', 'production'];

const area: React.CSSProperties = {
  width: '100%', fontFamily: 'ui-monospace, monospace', fontSize: 12, border: '1px solid var(--c-border)',
  borderRadius: 6, padding: 8, background: 'var(--c-bg-card)', color: 'var(--c-text)',
};

function Label({ children }: { children: React.ReactNode }) {
  return <div style={{ fontSize: 11, textTransform: 'uppercase', letterSpacing: '0.05em', color: 'var(--c-text-label)', margin: '10px 0 4px' }}>{children}</div>;
}

function Problems({ problems }: { problems: ValidationProblem[] }) {
  if (!problems.length) return <div style={{ fontSize: 13, color: '#059669' }}>No problems found.</div>;
  const colour = { error: '#dc2626', warning: '#ca8a04', info: 'var(--c-text-muted)' };
  return (
    <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12 }}>
      {problems.map((p, i) => (
        <li key={i} style={{ color: colour[p.level] }}><strong>{p.level}</strong> · {p.where}: {p.message}</li>
      ))}
    </ul>
  );
}

/** One object in the change: its file (hand objects) and its up/down SQL. */
function EntryCard({ e, editable, refTarget, onChange, onRemove }: {
  e: ChangeEntry;
  editable: boolean;
  refTarget: string | null;
  onChange: (next: ChangeEntry) => void;
  onRemove: () => void;
}) {
  const [showLive, setShowLive] = useState(false);
  const [testOwn, setTestOwn] = useState(!!(e.up.test || e.down.test));
  const comparable = ['table', 'view', 'materialized_view', 'dictionary'].includes(e.kind) && e.action !== 'create';
  const live = useShowCreate(showLive && comparable ? refTarget : null, e.object_id);
  const hand = e.origin === 'hand';
  const envs = ENVS.filter((env) => env !== 'test' || testOwn);

  function setSql(direction: 'up' | 'down', env: SchemaEnvironment, value: string) {
    const next: EnvSql = { ...e[direction], [env]: value };
    onChange({ ...e, [direction]: next });
  }

  return (
    <Card>
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Link to={objectHref(e.object_id)} className="font-mono text-sm">{e.object_id}</Link>
          <Badge variant="info">{e.action}</Badge>
          <Badge variant={hand ? 'default' : 'purple'}>{hand ? 'hand' : `generated (${e.origin})`}</Badge>
        </div>
        {editable && <Button size="sm" variant="ghost" onClick={onRemove}>Remove</Button>}
      </div>
      {e.note && <div style={{ fontSize: 12, color: '#ca8a04', marginTop: 6 }}>{e.note}</div>}

      {hand && e.action !== 'drop' && (
        <div style={{ display: 'grid', gridTemplateColumns: showLive ? '1fr 1fr' : '1fr', gap: 12 }}>
          <div>
            <Label>File text {editable ? '(edit here)' : ''}</Label>
            <textarea style={area} rows={Math.min(30, Math.max(8, e.after_sql.split('\n').length + 1))}
                      value={e.after_sql} readOnly={!editable}
                      onChange={(ev) => onChange({ ...e, after_sql: ev.target.value })} />
            {comparable && !showLive && (
              <button className="text-xs" style={{ color: 'var(--c-accent)' }} onClick={() => setShowLive(true)}>
                Show live SHOW CREATE on the reference
              </button>
            )}
          </div>
          {showLive && (
            <div>
              <Label>Live on the reference</Label>
              {live.isLoading ? <LoadingSpinner /> : (
                <textarea style={{ ...area, background: 'var(--c-bg-subtle)' }} readOnly
                          rows={Math.min(30, Math.max(8, (live.data?.ddl ?? '').split('\n').length + 1))}
                          value={live.data?.ddl ?? String(live.error?.message ?? '')} />
              )}
            </div>
          )}
        </div>
      )}
      {!hand && e.before_sql && (
        <details style={{ marginTop: 8 }}>
          <summary style={{ fontSize: 12, cursor: 'pointer' }}>Live DDL on the reference when it joined the change</summary>
          <pre style={{ ...area, whiteSpace: 'pre-wrap' }}>{e.before_sql}</pre>
        </details>
      )}

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
        {(['up', 'down'] as const).map((direction) => (
          <div key={direction}>
            {envs.map((env) => (
              <div key={env}>
                <Label>{direction} · {env}{env === 'production' ? ' (copies development unless changed)' : ''}</Label>
                <textarea style={area} rows={4} value={e[direction][env] ?? ''} readOnly={!editable}
                          placeholder={env === 'test' ? 'blank = same as development' : ''}
                          onChange={(ev) => setSql(direction, env, ev.target.value)} />
              </div>
            ))}
          </div>
        ))}
      </div>
      {editable && (
        <label style={{ fontSize: 12, display: 'block', marginTop: 6 }}>
          <input type="checkbox" checked={testOwn} onChange={(ev) => setTestOwn(ev.target.checked)} />{' '}
          test needs its own SQL (its server differs from development)
        </label>
      )}
    </Card>
  );
}

function AddObject({ onAdd }: { onAdd: (spec: ChangeEntryIn) => void }) {
  const [search, setSearch] = useState('');
  const [action, setAction] = useState<ChangeAction>('replace');
  const [kind, setKind] = useState('view');
  const [database, setDatabase] = useState('ct_reporting');
  const [name, setName] = useState('');
  const { data: objects = [] } = useSchemaObjects({});
  const matches = useMemo(
    () => (search.length < 2 ? [] : objects.filter((o) => o.id.includes(search.toLowerCase())).slice(0, 12)),
    [objects, search]);
  return (
    <Card>
      <div style={{ fontSize: 14, fontWeight: 600 }}>Add an object</div>
      <div className="flex flex-wrap items-center gap-2 text-sm" style={{ marginTop: 8 }}>
        <input className="border rounded px-2 py-1" style={{ width: 320 }} placeholder="Search registered objects (dv_task, scwt_task_raw…)"
               value={search} onChange={(e) => setSearch(e.target.value)} />
        <select className="border rounded px-2 py-1" value={action} onChange={(e) => setAction(e.target.value as ChangeAction)}>
          <option value="replace">change (view, dictionary, grant…)</option>
          <option value="alter">alter (table)</option>
          <option value="drop">drop</option>
        </select>
      </div>
      {matches.length > 0 && (
        <ul style={{ margin: '6px 0 0', paddingLeft: 18, fontSize: 12 }}>
          {matches.map((o) => (
            <li key={o.id}>
              <button className="font-mono" style={{ color: 'var(--c-accent)' }}
                      onClick={() => { onAdd({ object_id: o.id, action }); setSearch(''); }}>{o.id}</button>
              <span style={{ color: 'var(--c-text-muted)' }}> · {o.origin}</span>
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap items-center gap-2 text-sm" style={{ marginTop: 10 }}>
        <span>or a new hand object:</span>
        <select className="border rounded px-2 py-1" value={kind} onChange={(e) => setKind(e.target.value)}>
          {KINDS.map((k) => <option key={k} value={k}>{k}</option>)}
        </select>
        <select className="border rounded px-2 py-1" value={database} onChange={(e) => setDatabase(e.target.value)}>
          {DATABASES.map((d) => <option key={d} value={d}>{d}</option>)}
        </select>
        <input className="border rounded px-2 py-1" placeholder="name" value={name} onChange={(e) => setName(e.target.value)} />
        <Button size="sm" variant="secondary" disabled={!/^[A-Za-z_]\w*$/.test(name)}
                onClick={() => { onAdd({ kind, database, name, action: 'create' }); setName(''); }}>
          Add new
        </Button>
      </div>
    </Card>
  );
}

const toIn = (e: ChangeEntry): ChangeEntryIn => ({
  object_id: e.object_id, action: e.action, after_sql: e.after_sql, up: e.up, down: e.down,
});

export function SchemaChangePage() {
  const id = useParams().id ?? '';
  const navigate = useNavigate();
  const { data: change, isLoading, error } = useSchemaChange(id);
  const { data: targets = [] } = useSchemaTargets();
  const [entries, setEntries] = useState<ChangeEntry[]>([]);
  const [dirty, setDirty] = useState(false);
  const [problems, setProblems] = useState<ValidationProblem[] | null>(null);
  const run = useSchemaRun();
  const reference = targets.find((t) => t.is_reference)?.id ?? null;

  useEffect(() => { if (change && !dirty) setEntries(change.objects); }, [change, dirty]);

  const save = useSchemaMutation((objects: ChangeEntryIn[]) => schemaApi.updateChange(id, { objects }));
  const proposeM = useSchemaMutation(() => schemaApi.propose(id));
  const validateM = useSchemaMutation(() => schemaApi.validate(id));
  const submitM = useSchemaMutation(() => schemaApi.submit(id));
  const approveM = useSchemaMutation(() => schemaApi.approve(id));
  const deleteM = useSchemaMutation(() => schemaApi.deleteChange(id));

  if (isLoading) return <div className="p-6"><LoadingSpinner /></div>;
  if (error || !change) return <div className="p-6">Could not load the change: {String(error?.message ?? '')}</div>;
  const editable = change.status === 'draft';
  const busy = save.isPending || proposeM.isPending || validateM.isPending || submitM.isPending || approveM.isPending;
  const lastError = [save, proposeM, validateM, submitM, approveM, deleteM].find((m) => m.error)?.error as
    (Error & { detail?: { problems?: ValidationProblem[] } }) | undefined;

  async function persist(next = entries) {
    const saved = await save.mutateAsync(next.map(toIn));
    setEntries(saved.objects);
    setDirty(false);
  }

  return (
    <div className="p-6">
      <PageHeader
        title={change.title}
        description={`Change by ${change.created_by ?? 'someone'}${change.approved_by ? `, approved by ${change.approved_by}` : ''}`}
        actions={<ChangeStatusBadge status={change.status} />}
      />
      <SchemaTabs />
      <WhoBar />
      <div style={{ display: 'grid', gap: 16 }}>
        <Card>
          <div className="flex flex-wrap items-center gap-2">
            {editable && (
              <>
                <Button size="sm" variant="secondary" disabled={!dirty || busy} loading={save.isPending} onClick={() => persist()}>Save</Button>
                <Button size="sm" variant="secondary" disabled={busy || !entries.length}
                        onClick={async () => { if (dirty) await persist(); const c = await proposeM.mutateAsync(undefined); setEntries(c.objects); }}>
                  Propose up/down
                </Button>
                <Button size="sm" variant="secondary" disabled={busy || !entries.length}
                        onClick={async () => { if (dirty) await persist(); setProblems((await validateM.mutateAsync(undefined)).problems); }}>
                  Validate
                </Button>
                <Button size="sm" disabled={busy || !entries.length} loading={submitM.isPending}
                        onClick={async () => { if (dirty) await persist(); await submitM.mutateAsync(undefined); }}>
                  Submit for review
                </Button>
                <Button size="sm" variant="ghost" onClick={() => { if (confirm('Delete this draft?')) deleteM.mutate(undefined, { onSuccess: () => navigate('/schema/changes') }); }}>
                  Delete draft
                </Button>
              </>
            )}
            {change.status === 'review' && (
              <Button size="sm" loading={approveM.isPending} onClick={() => approveM.mutate(undefined)}>Approve</Button>
            )}
            {change.migration_version && (
              <span style={{ fontSize: 12, color: 'var(--c-text-muted)' }}>
                Migration <code>{change.migration_file}</code> — commit it, and the object files, to git.
              </span>
            )}
          </div>
          {lastError && (
            <div style={{ marginTop: 8, color: '#dc2626', fontSize: 12 }}>
              {lastError.detail?.problems ? <Problems problems={lastError.detail.problems} /> : String(lastError.message)}
            </div>
          )}
          {problems && <div style={{ marginTop: 8 }}><Problems problems={problems} /></div>}
        </Card>

        {editable && (
          <AddObject onAdd={async (spec) => {
            const next = [...entries.map(toIn), spec];
            const saved = await save.mutateAsync(next);
            setEntries(saved.objects);
            setDirty(false);
          }} />
        )}

        {entries.map((e, i) => (
          <EntryCard key={e.object_id} e={e} editable={editable} refTarget={reference}
                     onChange={(next) => { setEntries(entries.map((x, j) => (j === i ? next : x))); setDirty(true); }}
                     onRemove={() => { const next = entries.filter((_, j) => j !== i); setEntries(next); persist(next); }} />
        ))}

        {change.migration && (
          <Card>
            <Label>Houseplant migration {change.migration_version ? '' : '(preview; the version is set on submit)'}</Label>
            <pre style={{ ...area, whiteSpace: 'pre', overflow: 'auto', maxHeight: 400 }}>{change.migration}</pre>
            {(change.diff ?? []).filter((d) => d.diff).map((d) => (
              <div key={d.object_id}>
                <Label>Diff · {d.object_id}</Label>
                <pre style={{ ...area, whiteSpace: 'pre', overflow: 'auto', maxHeight: 300 }}>{d.diff}</pre>
              </div>
            ))}
          </Card>
        )}

        {['approved', 'applied', 'failed', 'rolled_back'].includes(change.status) && (
          <Card>
            <Label>Targets</Label>
            <table style={{ fontSize: 13, borderCollapse: 'collapse' }}>
              <tbody>
                {(change.targets ?? []).map((t) => (
                  <tr key={t.target_id}>
                    <td style={{ padding: '4px 16px 4px 0', fontWeight: 600 }}>{t.target}</td>
                    <td style={{ padding: '4px 16px 4px 0' }}><Badge variant="info">{t.environment}</Badge></td>
                    <td style={{ padding: '4px 16px 4px 0' }}>
                      {!t.has_ledger ? <span style={{ color: 'var(--c-text-muted)' }}>no ledger yet — initialise it on Targets</span>
                        : t.applied ? <Badge variant="success">applied</Badge> : <Badge>not applied</Badge>}
                    </td>
                    <td style={{ padding: '4px 0' }}>
                      {t.has_ledger && !t.applied && (
                        <Button size="sm" loading={run.running === t.target_id} disabled={!!run.running}
                                onClick={() => run.run(t.target_id, (onLine) => schemaApi.apply(id, t.target_id, onLine))}>
                          Apply
                        </Button>
                      )}
                      {t.applied && (
                        <Button size="sm" variant="secondary" loading={run.running === t.target_id}
                                disabled={!!run.running || !t.latest}
                                title={t.latest ? '' : 'Houseplant rolls back only the latest migration; make a new change instead'}
                                onClick={() => { if (confirm(`Roll ${change.title} back on ${t.target}?`)) run.run(t.target_id, (onLine) => schemaApi.rollback(id, t.target_id, onLine)); }}>
                          Roll back
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <CheckLog lines={run.log} error={run.error} />
          </Card>
        )}
      </div>
    </div>
  );
}
