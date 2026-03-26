import { useNavigate } from 'react-router-dom';
import { Zap, Calculator, BarChart3, Tag, Cable, Timer, Plus, GitBranch, ArrowRight } from 'lucide-react';
import { PageHeader } from '../components/common/PageHeader';
import { Button } from '../components/common/Button';
import { useEvents } from '../hooks/useEvents';
import { useAccumulators } from '../hooks/useAccumulators';
import { useMetrics } from '../hooks/useMetrics';
import { useTags } from '../hooks/useTags';
import { useCDCMappings } from '../hooks/useCDCMappings';
import { useEntityTrackers } from '../hooks/useEntityTrackers';

interface StatCardProps {
  label: string;
  value: number;
  icon: React.ReactNode;
  color: string;
}

function StatCard({ label, value, icon, color }: StatCardProps) {
  return (
    <div
      style={{
        background: 'var(--c-bg-card)',
        borderRadius: 12,
        border: '1px solid var(--c-border)',
        padding: 20,
        display: 'flex',
        alignItems: 'center',
        gap: 16,
      }}
    >
      <div
        className="flex items-center justify-center shrink-0"
        style={{
          width: 44,
          height: 44,
          borderRadius: 10,
          background: color,
        }}
      >
        {icon}
      </div>
      <div>
        <div className="tabular-nums" style={{ fontSize: 20, fontWeight: 700, color: 'var(--c-text)' }}>
          {value}
        </div>
        <div style={{ fontSize: 12, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
          {label}
        </div>
      </div>
    </div>
  );
}

interface QuickActionProps {
  title: string;
  description: string;
  icon: React.ReactNode;
  to: string;
}

function QuickAction({ title, description, icon, to }: QuickActionProps) {
  const navigate = useNavigate();
  return (
    <button
      onClick={() => navigate(to)}
      style={{
        background: 'var(--c-bg-card)',
        borderRadius: 12,
        border: '1px solid var(--c-border)',
        padding: 20,
        display: 'flex',
        alignItems: 'center',
        gap: 12,
        cursor: 'pointer',
        transition: 'all 0.15s',
        textAlign: 'left',
        fontFamily: 'inherit',
        width: '100%',
      }}
      onMouseEnter={(e) => { e.currentTarget.style.background = 'var(--c-bg-hover)'; }}
      onMouseLeave={(e) => { e.currentTarget.style.background = 'var(--c-bg-card)'; }}
    >
      <div style={{ color: 'var(--c-text-label)' }}>{icon}</div>
      <div style={{ flex: 1 }}>
        <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--c-text)' }}>{title}</div>
        <div style={{ fontSize: 12, color: 'var(--c-text-muted)', marginTop: 2 }}>{description}</div>
      </div>
      <ArrowRight style={{ width: 16, height: 16, color: 'var(--c-text-label)' }} />
    </button>
  );
}

export function Dashboard() {
  const { data: eventsData } = useEvents();
  const { data: accData } = useAccumulators();
  const { data: metricsData } = useMetrics();
  const { data: tagsData } = useTags();
  const { data: cdcData } = useCDCMappings();
  const { data: trackerData } = useEntityTrackers();

  const eventCount = eventsData?.data?.length ?? 0;
  const accCount = accData?.data?.length ?? 0;
  const metricCount = metricsData?.data?.length ?? 0;
  const tagCount = tagsData?.data?.length ?? 0;
  const cdcCount = cdcData?.data?.length ?? 0;
  const trackerCount = trackerData?.data?.length ?? 0;

  return (
    <div>
      <PageHeader
        title="Dashboard"
        description="Configure your Control Tower computation pipeline."
      />

      {/* Stats Grid */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 16, marginBottom: 24 }}>
        <StatCard label="Event Types" value={eventCount} icon={<Zap style={{ width: 20, height: 20, color: '#fff' }} />} color="#6366f1" />
        <StatCard label="Accumulators" value={accCount} icon={<Calculator style={{ width: 20, height: 20, color: '#fff' }} />} color="#8b5cf6" />
        <StatCard label="Metrics" value={metricCount} icon={<BarChart3 style={{ width: 20, height: 20, color: '#fff' }} />} color="#0d9488" />
        <StatCard label="Tags" value={tagCount} icon={<Tag style={{ width: 20, height: 20, color: '#fff' }} />} color="#eab308" />
        <StatCard label="CDC Mappings" value={cdcCount} icon={<Cable style={{ width: 20, height: 20, color: '#fff' }} />} color="#ec4899" />
        <StatCard label="Entity Trackers" value={trackerCount} icon={<Timer style={{ width: 20, height: 20, color: '#fff' }} />} color="#f97316" />
      </div>

      {/* Quick Actions */}
      <h2 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)', marginBottom: 12 }}>Quick Actions</h2>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
        <QuickAction
          title="Create Event Type"
          description="Define a new event type for the pipeline"
          icon={<Plus style={{ width: 18, height: 18 }} />}
          to="/events/new"
        />
        <QuickAction
          title="Create Metric"
          description="Define a new KPI formula"
          icon={<Plus style={{ width: 18, height: 18 }} />}
          to="/metrics/new"
        />
        <QuickAction
          title="View Pipeline"
          description="See the computation DAG visualization"
          icon={<GitBranch style={{ width: 18, height: 18 }} />}
          to="/pipeline"
        />
        <QuickAction
          title="Manage Tags"
          description="Organize metrics with categories"
          icon={<Tag style={{ width: 18, height: 18 }} />}
          to="/tags"
        />
      </div>

      {/* Getting Started */}
      {eventCount === 0 && (
        <div
          style={{
            marginTop: 24,
            background: 'var(--c-accent-light)',
            borderRadius: 12,
            border: '1px solid var(--c-border)',
            padding: 24,
          }}
        >
          <h3 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)', marginBottom: 8 }}>Getting Started</h3>
          <p style={{ fontSize: 13, color: 'var(--c-text-secondary)', marginBottom: 16 }}>
            Start by defining your event types, then create accumulators to fold events into running state, and finally define metrics as KPI formulae over accumulators.
          </p>
          <Button onClick={() => window.location.href = '/events/new'}>
            <Plus style={{ width: 15, height: 15 }} />
            Create Your First Event Type
          </Button>
        </div>
      )}
    </div>
  );
}
