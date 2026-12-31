import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { BeaconMark } from './BeaconMark'
import favicon from '../../../public/favicon.svg?raw'

describe('BeaconMark', () => {
  it('is named Beacon at the size asked for', () => {
    render(<BeaconMark size={40} />)
    expect(screen.getByRole('img', { name: 'Beacon' })).toHaveAttribute('width', '40')
  })
  it('is hidden from screen readers when decorative', () => {
    render(<BeaconMark decorative />)
    expect(screen.queryByRole('img')).toBeNull()
  })
  it('bare has no square and draws in the text colour for the user’s colour', () => {
    const { container, rerender } = render(<BeaconMark />)
    expect(container.querySelector('rect')).not.toBeNull()
    rerender(<BeaconMark bare />)
    expect(container.querySelector('rect')).toBeNull()
    const [rings, tower] = container.querySelectorAll('path')
    expect(rings).toHaveAttribute('opacity', '0.6')
    expect(rings.getAttribute('style')).toContain('stroke: var(--on-accent)')
    expect(tower.getAttribute('style')).toContain('fill: var(--on-accent)')
  })
  it('is the same drawing as the tab icon', () => {
    const { container } = render(<BeaconMark />)
    for (const p of container.querySelectorAll('path')) expect(favicon).toContain(p.getAttribute('d'))
  })
})
