import { useMemo } from 'react';
import { PageHeader } from '../components/common/PageHeader';
import { Badge } from '../components/common/Badge';
import { LoadingSpinner } from '../components/common/LoadingSpinner';
import { useEvents } from '../hooks/useEvents';
import { useAccumulators } from '../hooks/useAccumulators';
import { useMetrics } from '../hooks/useMetrics';
import type { Accumulator } from '../types/accumulator';
import type { Metric } from '../types/metric';

function PipelineNode({ type, label, sublabel, borderColor }: { type: string; label: string; sublabel?: string; borderColor: string }) {
  return (
    <div
      style={{
        background: 'var(--c-bg-card)',
        borderRadius: 10,
        border: '1px solid var(--c-border)',
        borderLeft: `3px solid ${borderColor}`,
        padding: '12px 16px',
        minWidth: 160,
        maxWidth: 220,
      }}
    >
      <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--c-text)' }}>{label}</div>
      {sublabel && (
        <div style={{ fontSize: 11, color: 'var(--c-text-muted)', marginTop: 2, fontFamily: type === 'metric' ? 'monospace' : undefined }}>
          {sublabel}
        </div>
      )}
    </div>
  );
}

function getAccumulatorDeps(acc: Accumulator): string[] {
  const match = acc.filter.match(/event_type\s*==\s*'([^']+)'/);
  return match ? [match[1]] : [];
}

function getMetricDeps(metric: Metric, accIds: Set<string>, metricIds: Set<string>): string[] {
  const deps: string[] = [];
  for (const id of accIds) {
    if (metric.formula.includes(id)) deps.push(id);
  }
  for (const id of metricIds) {
    if (id !== metric.id && metric.formula.includes(id)) deps.push(id);
  }
  return deps;
}

export function PipelineOverviewPage() {
  const { data: eventsData, isLoading: eventsLoading } = useEvents();
  const { data: accData, isLoading: accLoading } = useAccumulators();
  const { data: metricsData, isLoading: metricsLoading } = useMetrics();

  const events = eventsData?.data ?? [];
  const accumulators = accData?.data ?? [];
  const metrics = metricsData?.data ?? [];

  const isLoading = eventsLoading || accLoading || metricsLoading;

  const { accDeps, metricDeps } = useMemo(() => {
    const accIds = new Set(accumulators.map((a) => a.id));
    const metricIds = new Set(metrics.map((m) => m.id));
    return {
      accDeps: new Map(accumulators.map((a) => [a.id, getAccumulatorDeps(a)])),
      metricDeps: new Map(metrics.map((m) => [m.id, getMetricDeps(m, accIds, metricIds)])),
    };
  }, [accumulators, metrics]);

  if (isLoading) {
    return (
      <div className="flex items-center justify-center" style={{ padding: '64px 0' }}>
        <LoadingSpinner size="lg" />
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title="Pipeline Overview"
        description="Visual representation of the computation pipeline."
      />

      <div style={{ display: 'flex', flexDirection: 'column', gap: 32 }}>
        {/* Metrics Layer */}
        <div>
          <div className="flex items-center" style={{ gap: 8, marginBottom: 12 }}>
            <Badge variant="success">Layer 2</Badge>
            <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--c-text)' }}>Metrics (KPI Formulae)</span>
          </div>
          {metrics.length === 0 ? (
            <p style={{ fontSize: 13, color: 'var(--c-text-muted)', padding: '16px 0' }}>No metrics defined yet.</p>
          ) : (
            <div className="flex flex-wrap" style={{ gap: 12 }}>
              {metrics.map((m) => (
                <div key={m.id}>
                  <PipelineNode type="metric" label={m.display_name} sublabel={m.formula.length > 40 ? m.formula.slice(0, 40) + '...' : m.formula} borderColor="#0d9488" />
                  {(metricDeps.get(m.id) || []).length > 0 && (
                    <div style={{ fontSize: 10, color: 'var(--c-text-label)', marginTop: 4, paddingLeft: 8 }}>
                      depends on: {(metricDeps.get(m.id) || []).join(', ')}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Connector */}
        <div style={{ display: 'flex', justifyContent: 'center' }}>
          <div style={{ width: 2, height: 24, background: 'var(--c-border)' }} />
        </div>

        {/* Accumulators Layer */}
        <div>
          <div className="flex items-center" style={{ gap: 8, marginBottom: 12 }}>
            <Badge variant="purple">Layer 1</Badge>
            <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--c-text)' }}>Accumulators (Calculated Fields)</span>
          </div>
          {accumulators.length === 0 ? (
            <p style={{ fontSize: 13, color: 'var(--c-text-muted)', padding: '16px 0' }}>No accumulators defined yet.</p>
          ) : (
            <div className="flex flex-wrap" style={{ gap: 12 }}>
              {accumulators.map((a) => (
                <div key={a.id}>
                  <PipelineNode
                    type="accumulator"
                    label={a.display_name}
                    sublabel={`${a.type}${a.event_sources?.length ? ` (${a.event_sources.length} sources)` : ''}`}
                    borderColor="#8b5cf6"
                  />
                  {(accDeps.get(a.id) || []).length > 0 && (
                    <div style={{ fontSize: 10, color: 'var(--c-text-label)', marginTop: 4, paddingLeft: 8 }}>
                      from: {(accDeps.get(a.id) || []).join(', ')}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Connector */}
        <div style={{ display: 'flex', justifyContent: 'center' }}>
          <div style={{ width: 2, height: 24, background: 'var(--c-border)' }} />
        </div>

        {/* Events Layer */}
        <div>
          <div className="flex items-center" style={{ gap: 8, marginBottom: 12 }}>
            <Badge variant="info">Layer 0</Badge>
            <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--c-text)' }}>Event Types (Raw Events)</span>
          </div>
          {events.length === 0 ? (
            <p style={{ fontSize: 13, color: 'var(--c-text-muted)', padding: '16px 0' }}>No event types defined yet.</p>
          ) : (
            <div className="flex flex-wrap" style={{ gap: 12 }}>
              {events.map((e) => (
                <PipelineNode
                  key={e.id}
                  type="event"
                  label={e.name}
                  sublabel={`${e.fields.length} fields`}
                  borderColor="#6366f1"
                />
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
