import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'
import { BarChart } from './BarChart'

describe('BarChart', () => {
  it('renders a value bar per data point and its label', () => {
    const { getByText, container } = render(
      <BarChart labels={['West', 'East', 'South']} values={[428, 386, 512]} />
    )
    expect(container.querySelectorAll('[data-testid="bar-fill"]').length).toBe(3)
    expect(getByText('West')).toBeInTheDocument()
    expect(getByText('East')).toBeInTheDocument()
    expect(getByText('South')).toBeInTheDocument()
  })
})
