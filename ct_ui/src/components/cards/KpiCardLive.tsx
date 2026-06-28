import { KpiCard } from './KpiCard'
import { useMetricValue } from '../../hooks/useMetricValue'
import { metricValueToKpi } from '../../lib/metricCard'
import type { KpiData, MetricBinding } from '../../types/card'

export function KpiCardLive({ binding, fallback }: { binding: MetricBinding; fallback: KpiData }) {
  const { data, isLoading, isError } = useMetricValue(binding)

  if (isLoading) {
    return <div data-testid="kpi-loading" style={{ height: '100%', display: 'flex',
      alignItems: 'center', justifyContent: 'center', color: 'var(--text-faint)' }}>Loading…</div>
  }
  if (isError || !data) {
    return <div data-testid="kpi-error" style={{ height: '100%', display: 'flex',
      alignItems: 'center', justifyContent: 'center', color: 'var(--neg)' }}>Unavailable</div>
  }
  return <KpiCard data={metricValueToKpi(data)} />
}
