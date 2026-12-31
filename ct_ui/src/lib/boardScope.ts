import { createContext, useContext } from 'react'
import type { BoardVariable } from '../types/board'
import type { ParamValue, ReportParam } from '../types/report'

/** The board variable that anchors windows and date presets (ct_api DATE_VARIABLE). */
export const DATE_KEY = 'date'

/** The variables a board offers to add. Any other breakdown name works too. */
export const VARIABLE_CHOICES: { key: string; label: string }[] = [
  { key: DATE_KEY, label: 'Date' },
  { key: 'facility', label: 'Facility' },
  { key: 'warehouse', label: 'Warehouse' },
  { key: 'section', label: 'Section' },
  { key: 'company_code', label: 'Company' },
]

export function variableLabel(v: BoardVariable): string {
  return v.label || VARIABLE_CHOICES.find((c) => c.key === v.key)?.label || v.key
}

/** What a board's variables mean to a card: the Date (YYYY-MM-DD, null = live) and the
 *  breakdown values that are set. */
export interface BoardScope { asOf: string | null; values: Record<string, string> }

export const NO_SCOPE: BoardScope = { asOf: null, values: {} }

export function scopeOf(variables: BoardVariable[] | undefined): BoardScope {
  const values: Record<string, string> = {}
  let asOf: string | null = null
  for (const v of variables ?? []) {
    const value = v.value?.trim()
    if (!value) continue
    if (v.key === DATE_KEY) asOf = value
    else values[v.key] = value
  }
  return { asOf, values }
}

export const BoardScopeContext = createContext<BoardScope>(NO_SCOPE)

/** The board's variables as this card sees them: none when the card opts out. */
export function useBoardScope(ignore = false): BoardScope {
  const scope = useContext(BoardScopeContext)
  return ignore ? NO_SCOPE : scope
}

// --------------------------------------------------------------------------- URL

const PREFIX = 'bv.'

/** The board and variable values a link carries: ?board=<id>&bv.facility=1&bv.date=… */
export function readUrl(search = window.location.search): { board: string | null; values: Record<string, string> } {
  const q = new URLSearchParams(search)
  const values: Record<string, string> = {}
  q.forEach((v, k) => { if (k.startsWith(PREFIX)) values[k.slice(PREFIX.length)] = v })
  return { board: q.get('board'), values }
}

/** Put the open board and its variable values in the address bar, so a copied link opens
 *  the same view. Replaces the history entry: changing a filter is not a navigation. */
export function writeUrl(boardId: string, variables: BoardVariable[] | undefined) {
  const q = new URLSearchParams(window.location.search)
  for (const k of [...q.keys()]) if (k.startsWith(PREFIX)) q.delete(k)
  q.set('board', boardId)
  for (const v of variables ?? []) if (v.value?.trim()) q.set(PREFIX + v.key, v.value.trim())
  const next = `${window.location.pathname}?${q.toString()}${window.location.hash}`
  if (next !== `${window.location.pathname}${window.location.search}${window.location.hash}`) {
    window.history.replaceState(window.history.state, '', next)
  }
}

/** Off a board the address names none, so a reload or a copied link opens on the Briefing. */
export function clearUrl() {
  const q = new URLSearchParams(window.location.search)
  for (const k of [...q.keys()]) if (k === 'board' || k.startsWith(PREFIX)) q.delete(k)
  const s = q.toString()
  window.history.replaceState(window.history.state, '', window.location.pathname + (s ? `?${s}` : '') + window.location.hash)
}

const LAST_BOARD_KEY = 'beacon.board'

/** The board this browser had open last: the Briefing shows its key figures. */
export function lastBoard(): string | null {
  try { return localStorage.getItem(LAST_BOARD_KEY) } catch { return null /* storage blocked */ }
}
export function rememberBoard(id: string) {
  try { localStorage.setItem(LAST_BOARD_KEY, id) } catch { /* storage blocked */ }
}

/** The board's variables with any values the link carries in place of the saved ones. */
export function withUrlValues(variables: BoardVariable[] | undefined, url: Record<string, string>): BoardVariable[] {
  return (variables ?? []).map((v) => (v.key in url ? { ...v, value: url[v.key] } : v))
}

// --------------------------------------------------------------------------- reports

/** A report card's starting criteria: the card's saved values, then the board's variables
 *  for criteria named after one (by name or by the column they filter), the board's Date
 *  for date criteria. The report's own defaults come after (reportFormat.initialValues). */
export function reportValuesWithBoard(params: ReportParam[], saved: Record<string, ParamValue> | undefined,
  scope: BoardScope): Record<string, ParamValue> {
  const out: Record<string, ParamValue> = { ...(saved ?? {}) }
  for (const p of params) {
    if (p.name in out) continue
    // warehouse_code is the warehouse breakdown, as on metrics
    const names = [p.name, p.column, p.column?.replace(/_code$/, '')].filter((n): n is string => !!n)
    const fromBoard = names.map((n) => scope.values[n]).find((v) => v !== undefined)
    if (fromBoard !== undefined && p.type !== 'date' && p.type !== 'date_range') out[p.name] = fromBoard
    else if (p.type === 'date' && scope.asOf) out[p.name] = scope.asOf
  }
  return out
}
