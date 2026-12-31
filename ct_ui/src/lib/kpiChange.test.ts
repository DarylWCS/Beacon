import { describe, it, expect } from 'vitest'
import { kpiChange, kpiNumber } from './kpiChange'
import type { KpiData } from '../types/card'

const D = (over: Partial<KpiData> = {}): KpiData =>
  ({ value: '312', unit: '', delta: 14, deltaLabel: 'vs yesterday', spark: [], good: 'down', foot: '', ...over })

describe('kpiChange', () => {
  it('is the change since the last period, good or bad by the direction that is good', () => {
    expect(kpiChange(D())).toMatchObject({ up: true, isGood: false, tone: 'neg', text: '+14', hasTarget: false })
    expect(kpiChange(D({ value: '94.2', unit: '%', delta: -1.8 }))).toMatchObject({ up: false, tone: 'pos', text: '−1.8pp' })
  })
  it('is the gap to the target, in the colour of its status', () => {
    expect(kpiChange(D({ target: 300, variance: 12, variancePct: 4, rag: 'amber' }))).toMatchObject({ hasTarget: true, tone: 'warn', text: '+4%' })
  })
})

describe('kpiNumber', () => {
  it('is the share of the target on a value card that shows one', () => {
    const plan = D({ value: '1,260', variant: 'value', raw: 1260, target: 1500 })
    expect(kpiNumber(plan)).toEqual({ value: '84', unit: '%' })
    expect(kpiNumber({ ...plan, show: 'value' }).value).toBe('1,260')
    expect(kpiNumber({ ...plan, target: null }).value).toBe('1,260')
  })
})
