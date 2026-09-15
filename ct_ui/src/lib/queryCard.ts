import type { TableCol, TableData } from '../types/card'

export interface QueryResult {
  cols: TableCol[]
  rows: Record<string, unknown>[]
}

/**
 * Map a stored-query result onto the shape TableCard already renders.
 *
 * Pure so it can be tested directly. A column the query stopped returning shows as
 * empty rather than `undefined`, because a card outlives the query that seeded it and
 * a schema change should degrade quietly rather than render "undefined" at the user.
 */
export function queryResultToTable(result: QueryResult | undefined): TableData {
  if (!result) return { cols: [], rows: [] }
  const cols = result.cols ?? []
  const rows = (result.rows ?? []).map((row) => {
    const out: Record<string, unknown> = {}
    for (const col of cols) out[col.k] = row[col.k] ?? ''
    return out
  })
  return { cols, rows }
}
