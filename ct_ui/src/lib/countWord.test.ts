import { describe, it, expect } from 'vitest'
import { countWord } from './countWord'

describe('countWord', () => {
  it('writes counts up to ten as words, then as numbers', () => {
    expect([0, 1, 3, 10, 11].map(countWord)).toEqual(['No', 'One', 'Three', 'Ten', '11'])
  })
})
