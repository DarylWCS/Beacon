import type { ChatMessage } from '../types/chat'

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

/** What an answer took: "ran 2 measures and 1 query", or its number of steps when it read
 *  no data. A measure is known by the label ct_api gives it (app/ai/agent.py, _label_for). */
export function answerSummary({ steps = [], sql = [] }: Pick<ChatMessage, 'steps' | 'sql'>): string {
  const measures = steps.filter((s) => s.status === 'done' && s.label.startsWith('Previewed ')).length
  const ran = [
    measures > 0 && count(measures, 'measure', 'measures'),
    sql.length > 0 && count(sql.length, 'query', 'queries'),
  ].filter(Boolean).join(' and ')
  const failed = steps.filter((s) => s.status === 'error').length
  return [
    ran ? `ran ${ran}` : steps.length > 0 && count(steps.length, 'step', 'steps'),
    failed > 0 && `${failed} failed`,
  ].filter(Boolean).join(' · ')
}
