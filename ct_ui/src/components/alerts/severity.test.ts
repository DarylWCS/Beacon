import { describe, it, expect } from 'vitest'
import { SEV, needsDecision, sevOf } from './severity'
import type { Alert } from '../../types/alert'

describe('severity', () => {
  it('names the severities', () => {
    expect(['high', 'med', 'low'].map((s) => sevOf(s).label)).toEqual(['High', 'Medium', 'Low'])
  })
  it('falls back to low for an unknown severity', () => {
    expect(sevOf('bogus')).toBe(SEV.low)
  })
  it('waits for a decision while a high or medium alert is unread', () => {
    const a = (sev: Alert['sev'], unread: boolean) => needsDecision({ sev, unread } as Alert)
    expect([a('high', true), a('med', true), a('low', true), a('high', false)]).toEqual([true, true, false, false])
  })
})
