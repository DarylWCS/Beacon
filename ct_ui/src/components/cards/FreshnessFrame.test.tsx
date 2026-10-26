import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { FreshnessFrame } from './FreshnessFrame'
import type { MetricValue } from '../../types/card'

const base: MetricValue = { metric: 'm', display_name: 'M', unit: '' }

describe('FreshnessFrame', () => {
  it('shows when the numbers are from', () => {
    render(<FreshnessFrame value={{ ...base, as_of: '2026-10-03T10:42:00', stale: false }}><span>body</span></FreshnessFrame>)
    expect(screen.getByTestId('freshness-stamp').textContent).toBe('as of 10:42')
    expect(screen.getByTestId('freshness-body').style.opacity).toBe('1')
  })

  it('greys a stale card and says so', () => {
    render(<FreshnessFrame value={{ ...base, as_of: '2026-10-03T10:12:00', stale: true }}><span>body</span></FreshnessFrame>)
    expect(screen.getByTestId('freshness-stamp').textContent).toBe('Stale: last updated 10:12')
    expect(screen.getByTestId('freshness-body').style.opacity).toBe('0.45')
  })

  it('shows nothing extra when freshness is unknown', () => {
    render(<FreshnessFrame value={base}><span>body</span></FreshnessFrame>)
    expect(screen.queryByTestId('freshness-stamp')).toBeNull()
    expect(screen.getByText('body')).toBeTruthy()
  })
})

describe('FreshnessFrame without its stamp (KPI cards)', () => {
  it('still greys a stale card but leaves the time to the card', () => {
    render(<FreshnessFrame value={{ ...base, as_of: '2026-10-03T10:12:00', stale: true }} stamp={false}><span>body</span></FreshnessFrame>)
    expect(screen.queryByTestId('freshness-stamp')).toBeNull()
    expect(screen.getByTestId('freshness-body').style.opacity).toBe('0.45')
  })
})
