import { describe, it, expect } from 'vitest'
import { WINDOW_PRESETS, isValidCustomWindow } from './windowPresets'

describe('windowPresets', () => {
  it('exposes the preset pairs', () => {
    expect(WINDOW_PRESETS.map((p) => p.window)).toEqual(['24h', '48h', '7d', '30d'])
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
})
