import { describe, expect, it } from 'vitest'
import { daysFired, readRule, ruleNumber, ruleSentence } from './ruleText'

const METRICS = [
  { id: 'otd', display_name: 'On-time delivery' },
  { id: 'fill', display_name: 'Order fill rate' },
  { id: 'var', display_name: 'Count variance' },
]

describe('readRule', () => {
  it('finds the metric, the comparison and the number after it', () => {
    expect(readRule('Tell me when fill rate drops under 98% in any region.', METRICS))
      .toEqual({ metricId: 'fill', op: 'under', value: '98', action: 'Raise an alert for me' })
    expect(readRule('In aisle 12, if count variance is over 1.5% open a count task', METRICS))
      .toEqual({ metricId: 'var', op: 'over', value: '1.5', action: 'Open a count task' })
  })
  it('leaves empty what the words do not say', () => {
    expect(readRule('Every Monday, build the digest for 3 sites', METRICS)).toMatchObject({ metricId: '', value: '' })
    expect(readRule('when the rate is over 5', METRICS).metricId).toBe('')   // one shared word is a guess
  })
})

describe('ruleSentence', () => {
  it('writes the rule out, the metric and the value in bold', () => {
    const p = { metricId: 'fill', op: 'under' as const, value: '98', action: 'Notify the planner' as const }
    expect(ruleSentence(p, { display_name: 'Order fill rate', unit: '%' }, 'DC-South'))
      .toBe('When **order fill rate** is under **98%** for DC-South, notify the planner.')
    expect(ruleSentence({ ...p, op: 'equals', value: '0' }, { display_name: 'OTIF', unit: 'orders' }))
      .toBe('When **OTIF** equals **0 orders**, notify the planner.')
  })
})

describe('ruleNumber', () => {
  it('reads thousands, and refuses what is not a number', () => {
    expect(ruleNumber('1,500')).toBe(1500)
    expect(ruleNumber(' ')).toBeNull()
    expect(ruleNumber('soon')).toBeNull()
  })
})

describe('daysFired', () => {
  it('counts full days only, and skips days with no data', () => {
    const v = { spark: [97, 99, 0, 98, 10], has_data: [true, true, false, true, true], partial_last_bucket: true }
    expect(daysFired(v, 'under', 98)).toBe(1)
    expect(daysFired(v, 'over', 98)).toBe(1)
    expect(daysFired(v, 'equals', 98)).toBe(1)
  })
  it('counts at most 14 days, and knows no data from no match', () => {
    expect(daysFired({ spark: Array(20).fill(1) }, 'under', 2)).toBe(14)
    expect(daysFired({ spark: [] }, 'under', 2)).toBeNull()
    expect(daysFired({ spark: [5], has_data: [false] }, 'under', 9)).toBeNull()
  })
})
