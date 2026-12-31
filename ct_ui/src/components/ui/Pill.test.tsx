import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { Pill } from './Pill'

describe('Pill', () => {
  it('defaults to the neutral tone', () => {
    render(<Pill>In stock</Pill>)
    expect(screen.getByText('In stock')).toHaveClass('pill', 'pill-neutral')
  })
  it.each(['neg', 'warn', 'pos', 'neutral'] as const)('applies the %s tone', (tone) => {
    render(<Pill tone={tone}>Up</Pill>)
    expect(screen.getByText('Up')).toHaveClass('pill', `pill-${tone}`)
  })
})
