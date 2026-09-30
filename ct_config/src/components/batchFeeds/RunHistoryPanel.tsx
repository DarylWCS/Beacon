import { useState } from 'react';
import { ChevronDown, ChevronRight } from 'lucide-react';
import { useBatchFeedRuns } from '../../hooks/useBatchFeeds';
import { Badge } from '../common/Badge';
import type { BatchFeedRun, RunStatus, BatchFeedRunConfigSnapshot } from '../../types/batchFeed';

interface Props {
  feedId: string;
  currentTarget: string; // includes target_type prefix, e.g., "postgres: public.location"
}

const STATUS_VARIANT: Record<RunStatus, 'success' | 'danger' | 'warning' | 'info' | 'default'> = {
  success: 'success',
  failed: 'danger',
  running: 'info',
  cancelled: 'warning',
};

export function RunHistoryPanel({ feedId, currentTarget }: Props) {
  const { data, isLoading } = useBatchFeedRuns(feedId, 20, { refetchInterval: 5000 });
  const runs = data ?? [];

  return (
    <div
      style={{
        background: 'var(--c-bg-card)',
        borderRadius: 12,
        border: '1px solid var(--c-border)',
        padding: 24,
      }}
    >
      <h3 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)', marginBottom: 4 }}>Run History</h3>
      <p style={{ fontSize: 12, color: 'var(--c-text-muted)', marginBottom: 16 }}>
        Most recent 20 runs (auto-refreshes every 5s). Click a row to see the resolved config the runner used.
      </p>

      {isLoading ? (
        <p style={{ color: 'var(--c-text-muted)', fontSize: 13 }}>Loading…</p>
      ) : runs.length === 0 ? (
        <p style={{ color: 'var(--c-text-muted)', fontSize: 13 }}>No runs yet.</p>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {runs.map((r) => (
            <RunRow key={r.id} run={r} currentTarget={currentTarget} />
          ))}
        </div>
      )}
    </div>
  );
}

function RunRow({ run, currentTarget }: { run: BatchFeedRun; currentTarget: string }) {
  const [open, setOpen] = useState(false);
  const started = new Date(run.started_at);
  const finished = run.finished_at ? new Date(run.finished_at) : null;
  const durationMs = finished ? finished.getTime() - started.getTime() : null;
  const snap = run.config_snapshot ?? {};
  const ranTarget = snap.target_schema && snap.target_table
    ? `${snap.target_type ?? 'postgres'}: ${snap.target_schema}.${snap.target_table}`
    : null;
  const targetMismatch = ranTarget && currentTarget && ranTarget !== currentTarget;

  return (
    <div
      style={{
        borderRadius: 8,
        border: '1px solid var(--c-border-light)',
        background: 'var(--c-bg-subtle)',
        overflow: 'hidden',
      }}
    >
      <button
        type="button"
        onClick={() => setOpen(!open)}
        style={{
          width: '100%',
          display: 'grid',
          gridTemplateColumns: '24px 110px 1fr 100px 120px 90px 90px',
          gap: 12,
          alignItems: 'center',
          padding: '10px 12px',
          background: 'transparent',
          border: 'none',
          cursor: 'pointer',
          textAlign: 'left',
          fontSize: 12,
          fontFamily: 'inherit',
          color: 'inherit',
        }}
      >
        {open
          ? <ChevronDown style={{ width: 14, height: 14, color: 'var(--c-text-label)' }} />
          : <ChevronRight style={{ width: 14, height: 14, color: 'var(--c-text-label)' }} />}
        <Badge variant={STATUS_VARIANT[run.status]}>{run.status}</Badge>
        <div style={{ color: 'var(--c-text)', fontFamily: 'monospace', fontSize: 11 }}>
          {started.toLocaleString()}
          {targetMismatch && (
            <div style={{ color: '#f59e0b', marginTop: 2, fontFamily: 'inherit' }}>
              ⚠ ran against {ranTarget} (current target is {currentTarget})
            </div>
          )}
          {run.error_message && !targetMismatch && (
            <div style={{ color: '#ef4444', marginTop: 2, fontFamily: 'inherit' }}>{truncate(run.error_message, 140)}</div>
          )}
        </div>
        <span style={{ color: 'var(--c-text-secondary)' }}>{run.triggered_by}</span>
        <span style={{ color: 'var(--c-text-secondary)' }}>
          {durationMs !== null ? `${(durationMs / 1000).toFixed(1)}s` : '—'}
        </span>
        <span style={{ color: 'var(--c-text-secondary)' }}>{run.rows_read.toLocaleString()} read</span>
        <span style={{ color: 'var(--c-text-secondary)' }}>{run.rows_written.toLocaleString()} written</span>
      </button>

      {open && <RunDetails run={run} snap={snap} />}
    </div>
  );
}

function RunDetails({ run, snap }: { run: BatchFeedRun; snap: BatchFeedRunConfigSnapshot }) {
  const sourceCfg = snap.source_config ?? {};
  const targetCfg = snap.target_config ?? {};
  const targetLabel = (() => {
    if (snap.target_type === 'snowflake') {
      const db = (targetCfg.database as string) ?? '?';
      return `snowflake: ${db}.${snap.target_schema ?? '?'}.${snap.target_table ?? '?'}`;
    }
    return snap.target_schema && snap.target_table ? `postgres: ${snap.target_schema}.${snap.target_table}` : '—';
  })();
  const items: [string, React.ReactNode][] = [
    ['Source', snap.source_type ? `${snap.source_type}: ${(sourceCfg.schema as string) ?? '?'}.${(sourceCfg.table as string) ?? '?'}` : '—'],
    ['Where', (sourceCfg.where as string) || '—'],
    ['Target', targetLabel],
    ['Load mode', snap.load_mode ?? '—'],
  ];
  if (snap.load_mode === 'incremental') {
    items.push(
      ['Watermark column', snap.watermark_column ?? '—'],
      ['Watermark before → after', `${run.watermark_before ?? '—'} → ${run.watermark_after ?? '—'}`],
    );
  }
  if (snap.load_mode === 'snapshot_append') {
    items.push(['Snapshot date column', snap.snapshot_date_column ?? 'snapshot_date']);
  }
  items.push(
    ['Primary keys', snap.primary_key_columns?.length ? snap.primary_key_columns.join(', ') : '—'],
    ['Schedule', snap.schedule_cron ?? '—'],
    ['Batch size', snap.batch_size ?? '—'],
    ['Columns mapped', snap.column_count ?? '—'],
    ['Replication last updated', snap.feed_updated_at ?? '—'],
  );

  return (
    <div
      style={{
        padding: '12px 16px 16px 38px',
        borderTop: '1px solid var(--c-border-light)',
        background: 'var(--c-bg-card)',
        display: 'grid',
        gridTemplateColumns: 'minmax(140px, max-content) 1fr',
        rowGap: 6,
        columnGap: 16,
        fontSize: 12,
      }}
    >
      {items.map(([k, v]) => (
        <Row key={k} label={k}>{v}</Row>
      ))}
      {run.error_message && (
        <Row label="Error">
          <pre
            style={{
              margin: 0,
              padding: '8px 10px',
              background: 'var(--c-bg-subtle)',
              borderRadius: 6,
              fontSize: 11,
              fontFamily: 'monospace',
              whiteSpace: 'pre-wrap',
              wordBreak: 'break-word',
              color: '#ef4444',
            }}
          >{run.error_message}</pre>
        </Row>
      )}
    </div>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <>
      <div style={{ color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em', fontSize: 10, fontWeight: 500, paddingTop: 2 }}>
        {label}
      </div>
      <div style={{ color: 'var(--c-text)', fontFamily: 'monospace', fontSize: 12 }}>{children}</div>
    </>
  );
}

function truncate(s: string, n: number): string {
  return s.length <= n ? s : s.slice(0, n - 1) + '…';
}
