import { Link } from 'react-router-dom';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { Badge } from '../../components/common/Badge';
import { LoadingSpinner } from '../../components/common/LoadingSpinner';
import { EmptyState } from '../../components/common/EmptyState';
import { schemaApi } from '../../api/schema';
import { useSchemaCheck, useSchemaMutation, useSchemaTargets } from '../../hooks/useSchema';
import type { SchemaTarget } from '../../types/schema';
import { Card, CheckLog, SchemaTabs, objectHref, when } from './common';

function Count({ label, n, tone }: { label: string; n: number | undefined; tone: string }) {
  return (
    <div style={{ minWidth: 90 }}>
      <div style={{ fontSize: 11, textTransform: 'uppercase', letterSpacing: '0.05em', color: 'var(--c-text-label)' }}>{label}</div>
      <div style={{ fontSize: 22, fontWeight: 700, color: n ? tone : 'var(--c-text)' }}>{n ?? '–'}</div>
    </div>
  );
}

function IdList({ title, ids }: { title: string; ids?: string[] }) {
  if (!ids?.length) return null;
  return (
    <details style={{ marginTop: 8 }}>
      <summary style={{ fontSize: 13, cursor: 'pointer' }}>{title} ({ids.length})</summary>
      <ul style={{ margin: '6px 0 0 18px', fontSize: 12 }}>
        {ids.slice(0, 100).map((id) => <li key={id}><Link to={objectHref(id)} className="font-mono">{id}</Link></li>)}
        {ids.length > 100 && <li>… and {ids.length - 100} more (Objects page, filtered by status)</li>}
      </ul>
    </details>
  );
}

function TargetCard({ t, onCheck, running }: { t: SchemaTarget; onCheck: () => void; running: boolean }) {
  const s = t.last_check;
  const pending = useSchemaMutation(() => schemaApi.applyPending(t.id));
  const failing = (s?.invariants ?? []).filter((i) => !i.ok);
  return (
    <Card>
      <div className="flex items-start justify-between" style={{ gap: 12 }}>
        <div>
          <div className="flex items-center" style={{ gap: 8 }}>
            <span style={{ fontSize: 16, fontWeight: 600 }}>{t.name}</span>
            <Badge variant="info">{t.environment}</Badge>
            {t.is_reference && <Badge variant="purple">reference</Badge>}
            {s && <Badge variant={s.ok_overall ? 'success' : 'warning'}>{s.ok_overall ? 'matches the design' : 'differs'}</Badge>}
          </div>
          <div style={{ fontSize: 12, color: 'var(--c-text-muted)', marginTop: 4 }}>
            {t.host} · ClickHouse {t.ch_version ?? '?'} · schema version {t.has_ledger ? (t.schema_version ?? 'none') : 'not initialised'}
            {t.has_ledger && <> · <span style={{ color: t.pending.length ? '#ca8a04' : undefined }}>{t.pending.length} migration(s) pending</span></>}
            {' '}· checked {when(t.last_check_at)}
          </div>
        </div>
        <div className="flex gap-2">
          {t.has_ledger && t.pending.length > 0 && (
            <Button size="sm" loading={pending.isPending}
                    onClick={() => { if (confirm(`Apply ${t.pending.length} pending migration(s) to ${t.name}, in order?`)) pending.mutate(undefined); }}>
              Apply pending
            </Button>
          )}
          <Button size="sm" variant="secondary" loading={running} disabled={running} onClick={onCheck}>Check now</Button>
        </div>
      </div>
      {pending.data && (
        <div style={{ fontSize: 12, marginTop: 8 }}>
          {pending.data.results.map((r) => (
            <div key={r.version} style={{ color: r.ok ? '#059669' : '#dc2626' }}>{r.version}: {r.ok ? 'applied' : r.error}</div>
          ))}
        </div>
      )}
      {pending.error && <div style={{ color: '#dc2626', fontSize: 12, marginTop: 8 }}>{String(pending.error.message)}</div>}
      {s?.error && <div style={{ color: '#dc2626', fontSize: 13, marginTop: 10 }}>{s.error}</div>}
      {s && !s.error && (
        <>
          <div className="flex flex-wrap" style={{ gap: 20, marginTop: 14 }}>
            <Count label="Objects" n={s.objects} tone="var(--c-text)" />
            <Count label="OK" n={s.ok} tone="#059669" />
            <Count label="Missing" n={s.missing?.length} tone="#dc2626" />
            <Count label="Changed by hand" n={s.drifted_hand?.length} tone="#ca8a04" />
            <Count label="Rebuilt (generated)" n={s.drifted_generated?.length} tone="var(--c-text-secondary)" />
            <Count label="Extra" n={s.extra?.length} tone="#7c3aed" />
            <Count label="Invariants failing" n={failing.length} tone="#dc2626" />
          </div>
          <IdList title="Missing" ids={s.missing} />
          <IdList title="Changed by hand" ids={s.drifted_hand} />
          <IdList title="Extra: on the server, not in the design" ids={s.extra} />
          <IdList title="Hand objects that differ from their file" ids={s.file_mismatch} />
          {failing.map((i) => (
            <details key={i.name} style={{ marginTop: 8 }}>
              <summary style={{ fontSize: 13, cursor: 'pointer' }}>
                Invariant <code>{i.name}</code>: {i.error ?? `${i.count} row(s)`} — {i.says}
              </summary>
              <ul style={{ margin: '6px 0 0 18px', fontSize: 12 }} className="font-mono">
                {i.rows.slice(0, 50).map((r) => <li key={r.join('|')}>{r.join(' — ')}</li>)}
              </ul>
            </details>
          ))}
          {(s.drifted_generated?.length ?? 0) > 0 && (
            <div style={{ fontSize: 12, color: 'var(--c-text-muted)', marginTop: 10 }}>
              Generated objects are rebuilt by the writers and the measure builder, which do not record
              their DDL yet, so a rebuild shows here without raising the alert (plan Phase 3).
            </div>
          )}
        </>
      )}
    </Card>
  );
}

export function SchemaOverviewPage() {
  const { data: targets, isLoading } = useSchemaTargets();
  const check = useSchemaCheck();
  return (
    <div className="p-6">
      <PageHeader
        title="Schema"
        description="The design of record for every ClickHouse object, and how each server compares with it. Checked every night after the tenant check."
      />
      <SchemaTabs />
      {isLoading && <LoadingSpinner />}
      {!isLoading && !targets?.length && (
        <EmptyState title="No targets yet" description="Add a ClickHouse connection as a target on the Targets tab, starting with the server the event connection points at." />
      )}
      <CheckLog lines={check.log} error={check.error} />
      <div style={{ display: 'grid', gap: 16 }}>
        {targets?.map((t) => (
          <TargetCard key={t.id} t={t} running={check.running === t.id} onCheck={() => check.run(t.id)} />
        ))}
      </div>
    </div>
  );
}
