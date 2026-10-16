import { describe, it, expect, vi, afterEach } from 'vitest'
import { readUrl, reportValuesWithBoard, scopeOf, withUrlValues, writeUrl } from './boardScope'
import { getMetricValue } from '../api/metrics'
import type { ReportParam } from '../types/report'

const param = (p: Partial<ReportParam>): ReportParam => ({
  name: 'x', label: 'X', type: 'text', required: false, default: null, column: null,
  options: null, options_sql: null, help: null, ...p,
})

describe('scopeOf', () => {
  it('splits the Date from the breakdowns and drops unset values', () => {
    expect(scopeOf([
      { key: 'date', value: '2026-10-10' }, { key: 'facility', value: ' 1 ' },
      { key: 'warehouse', value: '' }, { key: 'section', value: null },
    ])).toEqual({ asOf: '2026-10-10', values: { facility: '1' } })
    expect(scopeOf(undefined)).toEqual({ asOf: null, values: {} })
  })
})

describe('the link', () => {
  afterEach(() => window.history.replaceState(null, '', '/'))

  it('reads the board and its values', () => {
    expect(readUrl('?board=b1&bv.facility=1&bv.date=2026-10-10&other=x'))
      .toEqual({ board: 'b1', values: { facility: '1', date: '2026-10-10' } })
  })

  it('puts link values over the saved ones, for variables the board has', () => {
    expect(withUrlValues([{ key: 'facility', value: '2' }, { key: 'warehouse', value: '01' }], { facility: '1', aisle: '3' }))
      .toEqual([{ key: 'facility', value: '1' }, { key: 'warehouse', value: '01' }])
  })

  it('writes the board and the set values, keeping other parameters', () => {
    window.history.replaceState(null, '', '/?keep=1&bv.old=9')
    writeUrl('b1', [{ key: 'facility', value: '1' }, { key: 'warehouse', value: null }])
    expect(window.location.search).toBe('?keep=1&board=b1&bv.facility=1')
  })
})

describe('report criteria from the board', () => {
  const params = [
    param({ name: 'wh', column: 'warehouse_code', type: 'select' }),
    param({ name: 'facility' }),
    param({ name: 'day', type: 'date' }),
    param({ name: 'when', type: 'date_range', column: 'ship_date' }),
  ]
  const scope = { asOf: '2026-10-10', values: { warehouse: '01', facility: '1' } }

  it('fills criteria named after a variable, and dates from the board Date', () => {
    expect(reportValuesWithBoard(params, {}, scope)).toEqual({ wh: '01', facility: '1', day: '2026-10-10' })
  })

  it("keeps the card's own values", () => {
    expect(reportValuesWithBoard(params, { facility: '7', day: '2026-01-01' }, scope))
      .toEqual({ facility: '7', day: '2026-01-01', wh: '01' })
  })
})

describe('getMetricValue with a board', () => {
  it('sends the Date and the variables as board filters', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({}) })
    vi.stubGlobal('fetch', fetchMock)
    await getMetricValue({ metric_id: 'm', window: '7d', bucket: '1d', filters: { section: '3' } }, false,
      { asOf: '2026-10-10', values: { facility: '1' } })
    const url = decodeURIComponent(fetchMock.mock.calls[0][0])
    expect(url).toContain('&filter=section:3')
    expect(url).toContain('&as_of=2026-10-10')
    expect(url).toContain('&board_filter=facility:1')
    vi.unstubAllGlobals()
  })
})
