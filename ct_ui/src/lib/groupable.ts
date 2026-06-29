import type { AccumulatorSummary } from '../api/accumulators'

const ID_RE = /[a-zA-Z_][a-zA-Z0-9_]*/g

/** Fields that can be a grouping dimension for a metric: the intersection of the
 *  field names of every event type the metric's referenced accumulators read from. */
export function groupableFields(
  formula: string,
  accumulators: AccumulatorSummary[],
  eventTypeFields: Record<string, string[]>,
): string[] {
  const ids = new Set(formula.match(ID_RE) ?? [])
  const referenced = accumulators.filter((a) => ids.has(a.id))
  const eventTypes = new Set<string>()
  for (const a of referenced) for (const s of a.event_sources) eventTypes.add(s.event_type)
  if (eventTypes.size === 0) return []
  let common: string[] | null = null
  for (const et of Array.from(eventTypes)) {
    const fields = eventTypeFields[et] ?? []
    if (common === null) {
      common = [...fields]
    } else {
      const fset = new Set(fields)
      common = common.filter((x) => fset.has(x))
    }
  }
  return (common ?? []).sort()
}
