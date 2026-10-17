import { StackedBarCard } from './StackedBarCard'
import { useMetricValue } from '../../hooks/useMetricValue'
import { FreshnessFrame } from './FreshnessFrame'
import { metricValueToStackedBar } from '../../lib/metricCard'
import type { MetricBinding } from '../../types/card'

export function StackedBarCardLive({ binding }: { binding: MetricBinding }) {
  const { data, isLoading, isError, error } = useMetricValue(binding, false, true)
  if (isLoading) return <div data-testid="card-loading" style={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--text-faint)' }}>Loading…</div>
  if (isError || !data) return <div data-testid="card-error" style={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--neg)', fontSize: 12, textAlign: 'center', padding: '0 16px' }}>{(error as Error)?.message ?? 'Unavailable'}</div>
  return (
    <FreshnessFrame value={data}>
      <StackedBarCard data={metricValueToStackedBar(data, !!binding.horizontal, binding.bucket)} />
    </FreshnessFrame>
  )
}
