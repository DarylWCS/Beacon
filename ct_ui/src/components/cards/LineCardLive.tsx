import { LineCard } from './LineCard'
import { useMetricValue } from '../../hooks/useMetricValue'
import { FreshnessFrame } from './FreshnessFrame'
import { metricValueToLine } from '../../lib/metricCard'
import type { MetricBinding } from '../../types/card'

export function LineCardLive({ binding }: { binding: MetricBinding }) {
  const { data, isLoading, isError } = useMetricValue(binding, !!binding.group_by)
  if (isLoading) return <div data-testid="card-loading" style={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--text-faint)' }}>Loading…</div>
  if (isError || !data) return <div data-testid="card-error" style={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--neg)' }}>Unavailable</div>
  return <FreshnessFrame value={data}><LineCard data={metricValueToLine(data, binding.bucket)} /></FreshnessFrame>
}
