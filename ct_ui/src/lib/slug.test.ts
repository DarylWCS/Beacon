import { describe, it, expect } from 'vitest'
import { slugify } from './slug'

describe('slugify', () => {
  it('lowercases and collapses non-alphanumerics to underscores', () => {
    expect(slugify('Picks per Hour')).toBe('picks_per_hour')
    expect(slugify('  Weight / Qty  ')).toBe('weight_qty')
    expect(slugify('A--B')).toBe('a_b')
  })
})
