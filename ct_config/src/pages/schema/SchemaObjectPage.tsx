import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { PageHeader } from '../../components/common/PageHeader';
import { Badge } from '../../components/common/Badge';
import { LoadingSpinner } from '../../components/common/LoadingSpinner';
import { useSchemaObject, useShowCreate } from '../../hooks/useSchema';
import { Card, FileMatch, SchemaTabs, StatusBadge, objectHref, when } from './common';
import { DescriptionEditor } from './DescriptionEditor';

const WHERE_USED_HREF: Record<string, (id: string) => string> = {
  feed: (id) => `/batch-feeds/${id}`,
  measure: (id) => `/accumulators/${id}`,
  report: (id) => `/reports/${id}`,
};

function Code({ text }: { text: string | null | undefined }) {
  return (
    <pre style={{
      background: 'var(--c-bg-subtle)', borderRadius: 8, padding: 12, fontSize: 12, overflow: 'auto',
      maxHeight: 520, margin: 0, whiteSpace: 'pre',
    }}>
      {text ?? '—'}
    </pre>
  );
}

function Label({ children }: { children: React.ReactNode }) {
  return <div style={{ fontSize: 11, textTransform: 'uppercase', letterSpacing: '0.05em', color: 'var(--c-text-label)', marginBottom: 6 }}>{children}</div>;
}

export function SchemaObjectPage() {
  const id = decodeURIComponent(useParams().id ?? '');
  const { data: o, isLoading, error } = useSchemaObject(id);
  const [liveTarget, setLiveTarget] = useState<string | null>(null);
  const live = useShowCreate(liveTarget, id);

  if (isLoading) return <div className="p-6"><LoadingSpinner /></div>;
  if (error || !o) return <div className="p-6">Could not load {id}: {String(error?.message ?? 'not found')}</div>;
  const comparable = ['table', 'view', 'materialized_view', 'dictionary'].includes(o.kind);
  const chosen = o.targets.find((t) => t.target_id === liveTarget);

  return (
    <div className="p-6">
      <PageHeader
        title={o.database === '_server' ? o.name : `${o.database}.${o.name}`}
        description={`${o.kind} · ${o.layer} layer · ${o.origin === 'hand' ? 'hand-written' : `generated from ${o.origin}`}`}
      />
      <SchemaTabs />
      <div style={{ display: 'grid', gap: 16 }}>
        <Card>
          <div className="flex flex-wrap" style={{ gap: 24, fontSize: 13 }}>
            {o.ddl_file && <div><Label>File</Label><code>{o.ddl_file}</code></div>}
            {o.generator && <div><Label>Generator</Label><code>{o.generator}</code>{o.origin_ref && <> for <code>{o.origin_ref}</code></>}</div>}
            {o.min_ch_version && <div><Label>Needs ClickHouse</Label>{o.min_ch_version}+</div>}
            {o.retired_at && <div><Label>Retired</Label>{when(o.retired_at)}</div>}
          </div>
          {!!o.depends_on?.length && (
            <div style={{ marginTop: 12, fontSize: 13 }}>
              <Label>Depends on</Label>
              <div className="flex flex-wrap" style={{ gap: 8 }}>
                {o.depends_on.map((d) => <Link key={d} to={objectHref(d)} className="font-mono text-xs">{d}</Link>)}
              </div>
            </div>
          )}
          {!!o.where_used.length && (
            <div style={{ marginTop: 12, fontSize: 13 }}>
              <Label>Where used</Label>
              <ul style={{ margin: 0, paddingLeft: 18 }}>
                {o.where_used.map((w) => (
                  <li key={`${w.type}:${w.id}:${w.role}`}>
                    {w.type} {WHERE_USED_HREF[w.type] ? <Link to={WHERE_USED_HREF[w.type](w.id)}>{w.name}</Link> : w.name}
                    {w.role === 'reads' ? ' reads it' : ' defines it'}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </Card>

        {['table', 'view', 'materialized_view', 'dictionary'].includes(o.kind) && (
          <DescriptionEditor key={o.id} objectId={o.id} catalogue={o.catalogue} />
        )}

        <Card>
          <Label>Status per target</Label>
          {o.targets.length === 0 && <div style={{ fontSize: 13 }}>Not checked on any target yet.</div>}
          <table style={{ fontSize: 13, borderCollapse: 'collapse' }}>
            <tbody>
              {o.targets.map((t) => (
                <tr key={t.target_id}>
                  <td style={{ padding: '4px 16px 4px 0' }}>{t.target}</td>
                  <td style={{ padding: '4px 16px 4px 0' }}><StatusBadge status={t.status} /></td>
                  <td style={{ padding: '4px 16px 4px 0' }}><FileMatch value={t.file_match} /></td>
                  <td style={{ padding: '4px 16px 4px 0', color: 'var(--c-text-muted)' }}>
                    {t.live_ddl_hash && <>hash {t.live_ddl_hash}{t.expected_ddl_hash !== t.live_ddl_hash && <>, expected {t.expected_ddl_hash}</>}</>}
                  </td>
                  <td style={{ padding: '4px 0', color: 'var(--c-text-muted)' }}>{when(t.checked_at)}</td>
                  <td style={{ padding: '4px 0 4px 16px' }}>
                    {comparable && t.status !== 'missing' && (
                      <button className="text-xs" style={{ color: 'var(--c-accent)' }} onClick={() => setLiveTarget(t.target_id)}>
                        Show live DDL
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>

        <div style={{ display: 'grid', gridTemplateColumns: liveTarget || !comparable ? '1fr 1fr' : '1fr', gap: 16 }}>
          <Card>
            <Label>{o.ddl_file ? 'File (design of record)' : 'Generated DDL'}</Label>
            {o.ddl
              ? <Code text={o.ddl} />
              : <div style={{ fontSize: 13 }}>
                  Generated objects get their DDL from the generator in ct-api (plan Phase 3). Until then,
                  compare with the live DDL.
                </div>}
          </Card>
          {(liveTarget || !comparable) && (
            <Card>
              <Label>
                Live on {chosen?.target ?? 'the target'} {comparable ? <Badge>SHOW CREATE</Badge> : <Badge>as the check reads it</Badge>}
              </Label>
              {comparable
                ? (live.isLoading ? <LoadingSpinner /> : <Code text={live.data?.ddl ?? String(live.error?.message ?? '')} />)
                : <Code text={o.targets[0]?.live_ddl} />}
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
