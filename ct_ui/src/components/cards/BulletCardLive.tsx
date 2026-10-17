import { BulletCard } from './BulletCard'
import { useMetricValue } from '../../hooks/useMetricValue'
import { FreshnessFrame } from './FreshnessFrame'
import { metricValueToBullet } from '../../lib/metricCard'
import type { MetricBinding } from '../../types/card'

export function BulletCardLive({ binding }: { binding: MetricBinding }) {
  const { data, isLoading, isError } = useMetricValue(binding)
  if (isLoading) return <div data-testid="card-loading" style={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--text-faint)' }}>Loading…</div>
  if (isError || !data) return <div data-testid="card-error" style={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--neg)' }}>Unavailable</div>
  return (
    <FreshnessFrame value={data}>
      <BulletCard data={metricValueToBullet(data, binding.good)} />
      {data.target_note && (
        <div data-testid="target-note" style={{ fontSize: 11, color: 'var(--text-faint)', marginTop: 6 }}>{data.target_note}</div>
      )}
    </FreshnessFrame>
  )
}
