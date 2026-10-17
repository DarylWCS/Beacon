import { BarCard } from './BarCard'
import { useMetricValue } from '../../hooks/useMetricValue'
import { FreshnessFrame } from './FreshnessFrame'
import { metricValueToBar } from '../../lib/metricCard'
import type { MetricBinding } from '../../types/card'

export function BarCardLive({ binding }: { binding: MetricBinding }) {
  const { data, isLoading, isError } = useMetricValue(binding)
  if (isLoading) return <div data-testid="card-loading" style={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--text-faint)' }}>Loading…</div>
  if (isError || !data) return <div data-testid="card-error" style={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--neg)' }}>Unavailable</div>
  return <FreshnessFrame value={data}><BarCard data={metricValueToBar(data, binding)} /></FreshnessFrame>
}
