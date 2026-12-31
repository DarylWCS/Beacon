import { describe, it, expect } from 'vitest'
import { SEV, sevOf } from './severity'

describe('severity', () => {
  it('names severities as the boards do', () => {
    expect(['high', 'med', 'low'].map((s) => sevOf(s).label)).toEqual(['Red', 'Amber', 'Info'])
  })
  it('falls back to info for an unknown severity', () => {
    expect(sevOf('bogus')).toBe(SEV.low)
  })
})
