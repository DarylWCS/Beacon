import { KpiCard } from './KpiCard'
import { useMetricValue } from '../../hooks/useMetricValue'
import { FreshnessFrame } from './FreshnessFrame'
import { metricValueToKpi } from '../../lib/metricCard'
import type { MetricBinding } from '../../types/card'

export function KpiCardLive({ binding }: { binding: MetricBinding }) {
  const { data, isLoading, isError } = useMetricValue(binding)

  if (isLoading) {
    return <div data-testid="kpi-loading" style={{ height: '100%', display: 'flex',
      alignItems: 'center', justifyContent: 'center', color: 'var(--text-faint)' }}>Loading…</div>
  }
  if (isError || !data) {
    return <div data-testid="kpi-error" style={{ height: '100%', display: 'flex',
      alignItems: 'center', justifyContent: 'center', color: 'var(--neg)' }}>Unavailable</div>
  }
  return <FreshnessFrame value={data} stamp={false}><KpiCard data={metricValueToKpi(data, binding.good, binding)} /></FreshnessFrame>
}
