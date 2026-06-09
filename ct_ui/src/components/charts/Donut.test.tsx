import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { Donut } from './Donut'

const SEGMENTS = [
  { name: 'Regional', value: 42 },
  { name: 'National', value: 31 },
  { name: 'Parcel', value: 27 },
]

describe('Donut', () => {
  it('renders an arc path per segment and the total in the center', () => {
    const { container } = render(<Donut segments={SEGMENTS} />)
    expect(container.querySelectorAll('path')).toHaveLength(3)
    expect(screen.getByText('100%')).toBeInTheDocument()
  })
  it('renders a legend row per segment with its name and percent', () => {
    render(<Donut segments={SEGMENTS} />)
    expect(screen.getByText('Regional')).toBeInTheDocument()
    expect(screen.getByText('42%')).toBeInTheDocument()
  })
})
