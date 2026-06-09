import { describe, it, expect } from 'vitest'
import { reorderCards } from './reorder'
import type { Card } from '../types/card'

function cards(...ids: string[]): Card[] {
  return ids.map((id, i) => ({ id, key: 'k', type: 'kpi', title: id, span: 1, position: i, data: {} as never }))
}

describe('reorderCards', () => {
  it('moves the active card before the over card and re-densifies positions', () => {
    const out = reorderCards(cards('a', 'b', 'c', 'd'), 'd', 'b')
    expect(out.map((c) => c.id)).toEqual(['a', 'd', 'b', 'c'])
    expect(out.map((c) => c.position)).toEqual([0, 1, 2, 3])
  })
  it('moving onto itself is a no-op', () => {
    const out = reorderCards(cards('a', 'b', 'c'), 'b', 'b')
    expect(out.map((c) => c.id)).toEqual(['a', 'b', 'c'])
  })
  it('returns the original list when an id is unknown', () => {
    const list = cards('a', 'b')
    expect(reorderCards(list, 'z', 'a')).toBe(list)
  })
})
