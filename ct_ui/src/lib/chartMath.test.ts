import { describe, expect, it } from 'vitest'
import { axisWidth } from './chartMath'

describe('axisWidth', () => {
  it('grows with the longest label, so none is cut off', () => {
    expect(axisWidth(['0', '50'])).toBe(40)
    expect(axisWidth(['$0', '$500K', '$1,000K'])).toBeGreaterThanOrEqual('$1,000K'.length * 7)
  })
})
