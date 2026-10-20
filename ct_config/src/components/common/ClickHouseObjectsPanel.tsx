import { Link } from 'react-router-dom';
import { Button } from './Button';
import { Badge } from './Badge';
import { schemaApi } from '../../api/schema';
import { useSchemaMutation, useSchemaObjects, useSchemaTargets } from '../../hooks/useSchema';

/** The ClickHouse objects a feed or a measure owns, with their status on the reference
 *  server and a Rebuild button (schema manager Phase 3). Saving the feed or measure builds
 *  them; this shows whether that worked, refreshing every 15 seconds. */
export function ClickHouseObjectsPanel({ origin, originRef, rebuild }: {
  origin: 'feed' | 'measure';
  originRef: string;
  /** What Rebuild calls; defaults to rebuilding the first object, which rebuilds its origin. */
  rebuild?: () => Promise<unknown>;
}) {
  const { data: targets = [] } = useSchemaTargets();
  const reference = targets.find((t) => t.is_reference);
  const { data: objects = [], isLoading } = useSchemaObjects({ origin, origin_ref: originRef, target: reference?.id }, 15000);
  const tenant = useSchemaObjects({ origin: 'tenant', target: reference?.id }, 15000);
  const tables = new Set(objects.filter((o) => o.kind === 'table').map((o) => `${o.database}.${o.name}`));
  const policies = (tenant.data ?? []).filter((p) => tables.has(p.origin_ref ?? ''));
  const all = [...objects, ...policies];
  const run = useSchemaMutation(() => rebuild ? rebuild() : schemaApi.rebuildObject(all[0].id));
  const ok = all.filter((o) => o.status === 'ok').length;

  return (
    <div style={{ background: 'var(--c-bg-card)', border: '1px solid var(--c-border)', borderRadius: 12, padding: 16 }}>
      <div className="flex items-center justify-between">
        <div>
          <div style={{ fontSize: 14, fontWeight: 600 }}>ClickHouse objects</div>
          <div style={{ fontSize: 12, color: 'var(--c-text-muted)' }}>
            {reference ? <>On {reference.name}: {ok} of {all.length} ok</> : 'No reference target registered (Schema → Targets)'}
          </div>
        </div>
        <Button size="sm" variant="secondary" loading={run.isPending} disabled={!all.length} onClick={() => run.mutate(undefined)}>
          Rebuild
        </Button>
      </div>
      {isLoading ? null : (
        <table style={{ fontSize: 13, marginTop: 10, borderCollapse: 'collapse' }}>
          <tbody>
            {all.map((o) => (
              <tr key={o.id}>
                <td style={{ padding: '3px 16px 3px 0' }}>
                  <Link to={`/schema/objects/${encodeURIComponent(o.id)}`} className="font-mono text-xs">
                    {o.database}.{o.name}
                  </Link>
                </td>
                <td style={{ padding: '3px 16px 3px 0', color: 'var(--c-text-muted)' }}>{o.kind.replace('_', ' ')}</td>
                <td style={{ padding: '3px 0' }}>
                  {o.status === 'ok' ? <Badge variant="success">ok</Badge>
                    : o.status === 'missing' ? <Badge variant="danger">missing</Badge>
                    : o.status === 'drifted' ? <Badge variant="warning">changed</Badge>
                    : <Badge>not built yet</Badge>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {run.error && <div style={{ color: '#dc2626', fontSize: 12, marginTop: 6 }}>{String(run.error.message)}</div>}
    </div>
  );
}
