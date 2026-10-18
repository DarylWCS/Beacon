import { describe, expect, it } from 'vitest'
import { hasAnswer, isStale, scopeKey } from './insight'
import type { InsightResult } from '../types/card'

const at = (iso: string): InsightResult => ({
  status: 'green', headline: 'h', findings: [], risks: [], checked: [], computed_at: iso,
})

describe('isStale', () => {
  const now = Date.parse('2026-10-18T10:00:00Z')
  it('is stale once older than max_age_s', () => {
    expect(isStale(at('2026-10-18T09:50:00Z'), { max_age_s: 900 }, now)).toBe(false)
    expect(isStale(at('2026-10-18T09:45:00Z'), { max_age_s: 900 }, now)).toBe(true)
  })
  it('never goes stale on a manual card, but a missing answer always is', () => {
    expect(isStale(at('2026-01-01T00:00:00Z'), { max_age_s: 0 }, now)).toBe(false)
    expect(isStale(null, { max_age_s: 0 }, now)).toBe(true)
  })
})

describe('scopeKey', () => {
  it('matches the server: date first, then set variables sorted by name', () => {
    expect(scopeKey({ asOf: null, values: {} })).toBe('date=')
    expect(scopeKey({ asOf: '2026-10-17', values: { warehouse: '02', facility: '1' } }))
      .toBe('date=2026-10-17;facility=1;warehouse=02')
  })
})

describe('hasAnswer', () => {
  it('tells a result from the empty data of a new card', () => {
    expect(hasAnswer({})).toBe(false)
    expect(hasAnswer(at('2026-10-18T09:50:00Z'))).toBe(true)
  })
})
