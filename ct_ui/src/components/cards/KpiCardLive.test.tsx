import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import { KpiCardLive } from './KpiCardLive'
import type { KpiData, MetricBinding } from '../../types/card'
import * as hook from '../../hooks/useMetricValue'

const binding: MetricBinding = { metric_id: 'pick_count', window: '24h', bucket: '1h' }
const fallback: KpiData = { value: '0', unit: '', delta: 0, deltaLabel: '', spark: [0], good: 'up', foot: '' }

beforeEach(() => vi.restoreAllMocks())

describe('KpiCardLive', () => {
  it('shows the live value when loaded', () => {
    vi.spyOn(hook, 'useMetricValue').mockReturnValue({
      data: { metric: 'pick_count', display_name: 'Pick count', unit: '/hr',
              value: 142, delta: 8.3, delta_label: 'vs prev 24h', spark: [1, 2, 3] },
      isLoading: false, isError: false,
    } as ReturnType<typeof hook.useMetricValue>)
    render(<KpiCardLive binding={binding} fallback={fallback} />)
    expect(screen.getByText('142')).toBeInTheDocument()
  })

  it('shows a loading state', () => {
    vi.spyOn(hook, 'useMetricValue').mockReturnValue({
      data: undefined, isLoading: true, isError: false,
    } as ReturnType<typeof hook.useMetricValue>)
    render(<KpiCardLive binding={binding} fallback={fallback} />)
    expect(screen.getByTestId('kpi-loading')).toBeInTheDocument()
  })

  it('shows an error state', () => {
    vi.spyOn(hook, 'useMetricValue').mockReturnValue({
      data: undefined, isLoading: false, isError: true,
    } as ReturnType<typeof hook.useMetricValue>)
    render(<KpiCardLive binding={binding} fallback={fallback} />)
    expect(screen.getByTestId('kpi-error')).toBeInTheDocument()
  })
})
