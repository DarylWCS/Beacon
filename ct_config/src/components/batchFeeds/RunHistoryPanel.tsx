import { useBatchFeedRuns } from '../../hooks/useBatchFeeds';
import { Badge } from '../common/Badge';
import type { BatchFeedRun, RunStatus } from '../../types/batchFeed';

interface Props {
  feedId: string;
}

const STATUS_VARIANT: Record<RunStatus, 'success' | 'danger' | 'warning' | 'info' | 'default'> = {
  success: 'success',
  failed: 'danger',
  running: 'info',
  cancelled: 'warning',
};

export function RunHistoryPanel({ feedId }: Props) {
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
        Most recent 20 runs (auto-refreshes every 5s).
      </p>

      {isLoading ? (
        <p style={{ color: 'var(--c-text-muted)', fontSize: 13 }}>Loading…</p>
      ) : runs.length === 0 ? (
        <p style={{ color: 'var(--c-text-muted)', fontSize: 13 }}>No runs yet.</p>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {runs.map((r) => (
            <RunRow key={r.id} run={r} />
          ))}
        </div>
      )}
    </div>
  );
}

function RunRow({ run }: { run: BatchFeedRun }) {
  const started = new Date(run.started_at);
  const finished = run.finished_at ? new Date(run.finished_at) : null;
  const durationMs = finished ? finished.getTime() - started.getTime() : null;

  return (
    <div
      style={{
        display: 'grid',
        gridTemplateColumns: '110px 1fr 100px 120px 90px 90px',
        gap: 12,
        alignItems: 'center',
        padding: '10px 12px',
        borderRadius: 8,
        border: '1px solid var(--c-border-light)',
        background: 'var(--c-bg-subtle)',
        fontSize: 12,
      }}
    >
      <Badge variant={STATUS_VARIANT[run.status]}>{run.status}</Badge>
      <div style={{ color: 'var(--c-text)', fontFamily: 'monospace', fontSize: 11 }}>
        {started.toLocaleString()}
        {run.error_message && (
          <div style={{ color: '#ef4444', marginTop: 2, fontFamily: 'inherit' }}>{run.error_message}</div>
        )}
      </div>
      <span style={{ color: 'var(--c-text-secondary)' }}>{run.triggered_by}</span>
      <span style={{ color: 'var(--c-text-secondary)' }}>
        {durationMs !== null ? `${(durationMs / 1000).toFixed(1)}s` : '—'}
      </span>
      <span style={{ color: 'var(--c-text-secondary)' }}>{run.rows_read.toLocaleString()} read</span>
      <span style={{ color: 'var(--c-text-secondary)' }}>{run.rows_written.toLocaleString()} written</span>
    </div>
  );
}
