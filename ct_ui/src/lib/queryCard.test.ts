import { describe, expect, it } from 'vitest'
import { queryResultToTable } from './queryCard'

describe('queryResultToTable', () => {
  it('maps columns in the declared order', () => {
    const out = queryResultToTable({
      cols: [{ k: 'status', label: 'Status' }, { k: 'n', label: 'Tasks' }],
      rows: [{ n: '220353', status: 'C' }],
    })
    expect(Object.keys(out.rows[0])).toEqual(['status', 'n'])
    expect(out.rows[0].status).toBe('C')
  })

  it('renders a missing column as empty rather than undefined', () => {
    // A card outlives the query that seeded it; a dropped column should degrade
    // quietly rather than print "undefined" at the user.
    const out = queryResultToTable({
      cols: [{ k: 'status', label: 'Status' }, { k: 'gone', label: 'Gone' }],
      rows: [{ status: 'C' }],
    })
    expect(out.rows[0].gone).toBe('')
  })

  it('handles no result at all', () => {
    expect(queryResultToTable(undefined)).toEqual({ cols: [], rows: [] })
  })

  it('handles an empty result set', () => {
    const out = queryResultToTable({ cols: [{ k: 'a', label: 'A' }], rows: [] })
    expect(out.cols).toHaveLength(1)
    expect(out.rows).toEqual([])
  })
})
