import { Icon } from '../ui/Icon'

export function CardComingSoon({ type, metricId }: { type: string; metricId: string }) {
  return (
    <div data-testid="card-coming-soon" style={{
      height: '100%', display: 'flex', flexDirection: 'column', alignItems: 'center',
      justifyContent: 'center', gap: 6, textAlign: 'center', color: 'var(--text-soft)', padding: 12,
    }}>
      <span style={{ color: 'var(--accent-strong)', display: 'inline-flex', alignItems: 'center', gap: 6, fontWeight: 600, fontSize: 13 }}>
        <Icon name="kpi" size={14} stroke={2} />Live data connected
      </span>
      <div style={{ fontSize: 12, color: 'var(--text-faint)' }}>{type} rendering coming soon</div>
      <div style={{ fontSize: 11, fontFamily: 'var(--mono, monospace)', color: 'var(--text-faint)' }}>metric: {metricId}</div>
    </div>
  )
}
