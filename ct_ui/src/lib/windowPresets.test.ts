import { describe, it, expect } from 'vitest'
import { WINDOW_PRESETS, bucketFitsDetail, isValidCustomWindow } from './windowPresets'

describe('windowPresets', () => {
  it('exposes the preset pairs', () => {
    expect(WINDOW_PRESETS.map((p) => p.window)).toEqual(['24h', '48h', '7d', '30d', '12w', '12M'])
    expect(WINDOW_PRESETS.every((p) => p.label && p.bucket)).toBe(true)
  })

  it('accepts a window that is a positive multiple of the bucket', () => {
    expect(isValidCustomWindow('24h', '1h')).toBe(true)
    expect(isValidCustomWindow('7d', '1d')).toBe(true)
    expect(isValidCustomWindow('48h', '6h')).toBe(true)
  })

  it('rejects non-multiples, zero, and unparseable input', () => {
    expect(isValidCustomWindow('24h', '5h')).toBe(false)
    expect(isValidCustomWindow('0h', '1h')).toBe(false)
    expect(isValidCustomWindow('banana', '1h')).toBe(false)
    expect(isValidCustomWindow('24h', '0h')).toBe(false)
  })

  it('accepts calendar buckets only with matching windows', () => {
    expect(isValidCustomWindow('12w', '1w')).toBe(true)
    expect(isValidCustomWindow('84d', '1w')).toBe(true)
    expect(isValidCustomWindow('12M', '1M')).toBe(true)
    expect(isValidCustomWindow('90d', '1M')).toBe(false)
    expect(isValidCustomWindow('12M', '1d')).toBe(false)
    expect(isValidCustomWindow('10d', '1w')).toBe(false)
    expect(isValidCustomWindow('12w', '2w')).toBe(false)
  })

  it('keeps buckets no finer than the metric detail level', () => {
    expect(bucketFitsDetail('1h', '1h')).toBe(true)
    expect(bucketFitsDetail('1d', '1h')).toBe(true)
    expect(bucketFitsDetail('1h', '1d')).toBe(false)
    expect(bucketFitsDetail('15m', '1h')).toBe(false)
    expect(bucketFitsDetail('1w', '1d')).toBe(true)
    expect(bucketFitsDetail('1M', '1d')).toBe(true)
    expect(bucketFitsDetail('1h', null)).toBe(true)
  })
})
