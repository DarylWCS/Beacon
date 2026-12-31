import { describe, expect, it } from 'vitest'
import { answerSummary } from './answerSummary'

const step = (label: string, status: 'done' | 'error' | 'running' = 'done') => ({ id: label, label, status })

describe('answerSummary', () => {
  it('counts the measures and queries that ran', () => {
    expect(answerSummary({ steps: [step('Previewed otd over 7d')], sql: [] })).toBe('ran 1 measure')
    expect(answerSummary({ steps: [step('Ran a query')], sql: [{ sql: 'a' }, { sql: 'b' }] })).toBe('ran 2 queries')
  })
  it('counts steps when no data was read, says what failed, and nothing when nothing ran', () => {
    expect(answerSummary({ steps: [step('Checked the existing metrics')] })).toBe('1 step')
    expect(answerSummary({ steps: [step('Previewed otd over 7d', 'error')] })).toBe('1 step · 1 failed')
    expect(answerSummary({})).toBe('')
  })
})
