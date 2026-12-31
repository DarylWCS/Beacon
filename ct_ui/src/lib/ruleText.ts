import type { MetricSummary } from '../api/metrics'
import type { MetricValue } from '../types/card'

export type RuleOp = 'under' | 'over' | 'equals'
export const RULE_ACTIONS = ['Raise an alert for me', 'Notify the planner', 'Open a count task', 'Propose a re-route'] as const
export type RuleAction = (typeof RULE_ACTIONS)[number]

/** The parts of a rule. `value` is a number as typed, in the metric's own unit. */
export interface RuleParts {
  metricId: string
  op: RuleOp
  value: string
  action: RuleAction
}

const OP_WORDS: [RuleOp, RegExp][] = [
  ['under', /\b(?:under|below|less than|lower than|fewer than)\b/i],
  ['over', /\b(?:over|above|more than|higher than|greater than|exceeds?)\b/i],
  ['equals', /\b(?:equals?|exactly)\b/i],
]
const words = (s: string) => s.toLowerCase().match(/[a-z0-9]+/g) ?? []

/** What a sentence seems to ask for, by its words alone: no model reads it. Whatever is not
 *  there is left empty for the reader to choose. */
export function readRule(text: string, metrics: Pick<MetricSummary, 'id' | 'display_name'>[]): RuleParts {
  const said = new Set(words(text))
  let metricId = ''
  let best = 0
  for (const m of metrics) {
    const name = words(m.display_name)
    const hits = name.filter((w) => said.has(w)).length
    // the whole name, or most of a longer one: "fill rate" is "Order fill rate"
    const score = hits === name.length ? hits + 1 : hits >= 2 && hits / name.length > 0.5 ? hits : 0
    if (score > best) { best = score; metricId = m.id }
  }

  const found = OP_WORDS.map(([op, re]) => ({ op, at: text.search(re) })).filter((o) => o.at >= 0).sort((a, b) => a.at - b.at)[0]
  // the number compared with is the first one after "under"; any other could be a SKU or an aisle
  const value = found ? text.slice(found.at).match(/\d[\d,]*(?:\.\d+)?/)?.[0] ?? '' : ''

  const action: RuleAction = /\bplanner\b/i.test(text) ? 'Notify the planner'
    : /\bcount task\b/i.test(text) ? 'Open a count task'
      : /\bre-?route\b/i.test(text) ? 'Propose a re-route'
        : 'Raise an alert for me'
  return { metricId, op: found?.op ?? 'under', value, action }
}

/** The value as a number, or null when it is not one. */
export function ruleNumber(value: string): number | null {
  const n = Number(value.replace(/,/g, ''))
  return value.trim() && Number.isFinite(n) ? n : null
}

const lowerFirst = (s: string) => (/^[A-Z][a-z]/.test(s) ? s[0].toLowerCase() + s.slice(1) : s)

/** "When **order fill rate** is under **98%** for DC-South, notify the planner." */
export function ruleSentence(p: RuleParts, metric: Pick<MetricSummary, 'display_name' | 'unit'>, forValue?: string): string {
  const unit = metric.unit === '%' ? '%' : metric.unit ? ` ${metric.unit}` : ''
  const is = p.op === 'equals' ? 'equals' : `is ${p.op}`
  return `When **${lowerFirst(metric.display_name)}** ${is} **${p.value.trim()}${unit}**`
    + `${forValue ? ` for ${forValue}` : ''}, ${lowerFirst(p.action)}.`
}

export const RULE_DAYS = 14

/** On how many of the last 14 full days the condition was met, or null when there is no data. */
export function daysFired(v: Pick<MetricValue, 'spark' | 'has_data' | 'partial_last_bucket'>, op: RuleOp, limit: number): number | null {
  let days = (v.spark ?? []).filter((_, i, all) => v.has_data?.[i] !== false && !(v.partial_last_bucket && i === all.length - 1))
  days = days.slice(-RULE_DAYS)
  if (!days.length) return null
  return days.filter((x) => (op === 'under' ? x < limit : op === 'over' ? x > limit : x === limit)).length
}
