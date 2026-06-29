import { describe, it, expect } from 'vitest'
import { groupableFields } from './groupable'
import type { AccumulatorSummary } from '../api/accumulators'

const accs: AccumulatorSummary[] = [
  { id: 'picks', display_name: 'Picks', type: 'COUNT', event_sources: [{ event_type: 'Perform a Pick', field: '' }] },
  { id: 'moves', display_name: 'Moves', type: 'COUNT', event_sources: [{ event_type: 'Item Movement', field: '' }] },
]
const fields = {
  'Perform a Pick': ['Warehouse', 'Employee', 'Pick Qty'],
  'Item Movement': ['Warehouse', 'Zone'],
}

describe('groupableFields', () => {
  it('returns the fields of a single-accumulator metric event type', () => {
    expect(groupableFields('picks', accs, fields)).toEqual(['Employee', 'Pick Qty', 'Warehouse'])
  })
  it('intersects fields across a multi-accumulator metric', () => {
    expect(groupableFields('picks / moves', accs, fields)).toEqual(['Warehouse'])
  })
  it('returns [] when the metric references no known accumulators', () => {
    expect(groupableFields('ghost', accs, fields)).toEqual([])
  })
})
