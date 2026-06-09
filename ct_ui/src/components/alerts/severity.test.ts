import { describe, it, expect } from 'vitest'
import { SEV, sevOf, sevColor } from './severity'

describe('severity', () => {
  it('maps known severities to their token set', () => {
    expect(sevOf('high')).toBe(SEV.high)
    expect(sevOf('med')).toBe(SEV.med)
    expect(sevOf('low')).toBe(SEV.low)
  })
  it('falls back to low for an unknown severity', () => {
    expect(sevOf('bogus')).toBe(SEV.low)
  })
  it('colors the trend chart by severity', () => {
    expect(sevColor('high')).toBe('var(--neg)')
    expect(sevColor('med')).toBe('var(--warn)')
    expect(sevColor('low')).toBe('var(--accent)')
  })
})
