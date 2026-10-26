import { describe, it, expect } from 'vitest'
import { clockTime, formatKpiValue, formatterFor, kpiDeltaSuffix } from './format'

describe('formatterFor', () => {
  it('maps known yfmt tokens', () => {
    expect(formatterFor('usdK')(280)).toBe('$280K')
    expect(formatterFor('divK1')(4200)).toBe('4.2K')
    expect(formatterFor('plainK')(428)).toBe('428K')
  })
  it('falls back to String() for unknown/missing tokens', () => {
    expect(formatterFor(undefined)(42)).toBe('42')
    expect(formatterFor('nope')(42)).toBe('42')
  })
})

describe('kpiDeltaSuffix', () => {
  it("returns 'pp' for percent or decimal values, '' otherwise", () => {
    expect(kpiDeltaSuffix('94.2', '%')).toBe('pp')
    expect(kpiDeltaSuffix('312', '')).toBe('')
    expect(kpiDeltaSuffix('$4.82', 'M')).toBe('pp')
    expect(kpiDeltaSuffix('97', '%')).toBe('pp')
  })
})

describe('formatKpiValue', () => {
  it('separates thousands below 100,000, with at most one decimal', () => {
    expect(formatKpiValue(1260)).toBe('1,260')
    expect(formatKpiValue(99_999.94)).toBe('99,999.9')
    expect(formatKpiValue(94.25)).toBe('94.3')
  })
  it('shortens from 100,000: K to the unit, M to two decimals', () => {
    expect(formatKpiValue(100_000)).toBe('100K')
    expect(formatKpiValue(126_400)).toBe('126K')
    expect(formatKpiValue(999_400)).toBe('999K')
    expect(formatKpiValue(999_600)).toBe('1M')
    expect(formatKpiValue(1_260_000)).toBe('1.26M')
    expect(formatKpiValue(-2_500_000)).toBe('-2.5M')
  })
  it('an abbreviated count keeps a plain delta suffix', () => {
    expect(kpiDeltaSuffix('1.26M', '')).toBe('')
    expect(kpiDeltaSuffix('126K', '')).toBe('')
  })
})

describe('clockTime', () => {
  it('reads HH:MM from a zone-less ISO time, as written', () => {
    expect(clockTime('2026-10-23T10:42:00')).toBe('10:42')
    expect(clockTime('15:42')).toBe('15:42')
    expect(clockTime(null)).toBe('')
    expect(clockTime('2026-10-23')).toBe('')
  })
})
