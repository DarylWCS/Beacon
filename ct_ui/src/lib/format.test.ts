import { describe, it, expect } from 'vitest'
import { formatterFor, kpiDeltaSuffix } from './format'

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
