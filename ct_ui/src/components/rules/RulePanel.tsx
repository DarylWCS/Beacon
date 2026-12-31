import { useId, useState } from 'react'
import { useQueries, useQuery } from '@tanstack/react-query'
import { getDimensionValues } from '../../api/metrics'
import { useMetrics } from '../../hooks/useMetrics'
import { metricValueOptions } from '../../hooks/useMetricValue'
import { NO_SCOPE, variableLabel } from '../../lib/boardScope'
import {
  RULE_ACTIONS, RULE_DAYS, daysFired, readRule, ruleNumber, ruleSentence,
  type RuleAction, type RuleOp, type RuleParts,
} from '../../lib/ruleText'
import { Button } from '../ui/Button'
import type { Rule } from '../../types/rule'

const MODES = [{ mode: 'ask_first', label: 'Ask me first' }, { mode: 'auto', label: 'Run on its own' }] as const
const plain = (sentence: string) => sentence.replace(/\*\*/g, '')

/** A rule in the reader's own words, and what Beacon read in them. A field follows the
 *  words until the reader sets it. */
export function RulePanel({ rule, autoFocus = false, onSave, onCancel }: {
  /** The rule being edited; without one the panel makes a new rule. */
  rule?: Rule
  /** Start in the text box: the panel was asked for. */
  autoFocus?: boolean
  onSave: (sentence: string, mode: Rule['mode']) => void
  onCancel?: () => void
}) {
  const id = useId()
  const metricsQ = useMetrics()
  const metrics = metricsQ.data ?? []
  const start = rule ? plain(rule.sentence) : ''
  const [text, setText] = useState(start)
  const [mode, setMode] = useState<Rule['mode']>(rule?.mode ?? 'ask_first')
  const [set, setSet] = useState<Partial<RuleParts>>({})
  // "breakdown:value", '' for Any
  const [scope, setScope] = useState('')

  const parts = { ...readRule(text, metrics), ...set }
  const metric = metrics.find((m) => m.id === parts.metricId)
  const limit = ruleNumber(parts.value)
  const change = (patch: Partial<RuleParts>) => setSet((s) => ({ ...s, ...patch }))

  const breakdowns = metric?.breakdowns ?? []
  const values = useQueries({
    queries: breakdowns.map((b) => ({
      queryKey: ['dimension-values', parts.metricId, b],
      queryFn: () => getDimensionValues(parts.metricId, b),
      staleTime: 5 * 60_000,
    })),
  })
  const cut = scope.indexOf(':')
  const forValue = scope.slice(cut + 1)

  const complete = !!metric && limit !== null
  // A sample rule may say more than the fields can ("Every Monday…"): it can still change
  // how it runs, and keeps its own sentence.
  const untouched = !!rule && text === start && Object.keys(set).length === 0 && !scope
  const save = () => {
    if (untouched) onSave(rule.sentence, mode)
    else if (complete) onSave(ruleSentence(parts, metric, forValue), mode)
  }

  return (
    <div className="rule-panel">
      <h2>{rule ? 'Edit rule' : 'New rule'}</h2>
      <div className="rule-field">
        <label htmlFor={`${id}-say`}>Say it in your own words</label>
        <textarea id={`${id}-say`} rows={3} value={text} autoFocus={autoFocus} placeholder="Tell me when fill rate drops under 98%."
          onChange={(e) => setText(e.target.value)} />
      </div>

      <p className="label-line">Beacon read it as</p>
      <div className="rule-read">
        <div className="rule-field">
          <label htmlFor={`${id}-when`}>When</label>
          <select id={`${id}-when`} value={metric?.id ?? ''} onChange={(e) => { change({ metricId: e.target.value }); setScope('') }}>
            <option value="" disabled>
              {metricsQ.isError ? 'Metrics are unavailable' : metricsQ.isLoading ? 'Loading…' : metrics.length ? 'Choose a metric' : 'No metrics yet'}
            </option>
            {metrics.map((m) => <option key={m.id} value={m.id}>{m.display_name}</option>)}
          </select>
        </div>
        <div className="rule-pair">
          <div className="rule-field">
            <label htmlFor={`${id}-is`}>Is</label>
            <select id={`${id}-is`} value={parts.op} onChange={(e) => change({ op: e.target.value as RuleOp })}>
              <option value="under">Under</option>
              <option value="over">Over</option>
              <option value="equals">Equals</option>
            </select>
          </div>
          <div className="rule-field">
            <label htmlFor={`${id}-value`}>Value{metric?.unit ? ` (${metric.unit})` : ''}</label>
            <input id={`${id}-value`} type="text" inputMode="decimal" value={parts.value}
              onChange={(e) => change({ value: e.target.value })} />
          </div>
        </div>
        <div className="rule-field">
          <label htmlFor={`${id}-for`}>For</label>
          <select id={`${id}-for`} value={scope} onChange={(e) => setScope(e.target.value)}>
            <option value="">Any</option>
            {breakdowns.map((b, i) => !!values[i]?.data?.length && (
              <optgroup key={b} label={variableLabel({ key: b, value: null })}>
                {values[i].data.map((v) => <option key={v} value={`${b}:${v}`}>{v}</option>)}
              </optgroup>
            ))}
          </select>
        </div>
        <div className="rule-field">
          <label htmlFor={`${id}-then`}>Then</label>
          <select id={`${id}-then`} value={parts.action} onChange={(e) => change({ action: e.target.value as RuleAction })}>
            {RULE_ACTIONS.map((a) => <option key={a}>{a}</option>)}
          </select>
        </div>
      </div>

      <div className="rule-pair" role="group" aria-label="How it runs">
        {MODES.map((m) => (
          <Button key={m.mode} size="lg" variant={mode === m.mode ? 'dark' : 'outline'} aria-pressed={mode === m.mode}
            onClick={() => setMode(m.mode)}>{m.label}</Button>
        ))}
      </div>

      <p className="rule-fired" role="status">
        {complete
          ? <WouldHaveFired metricId={metric.id} op={parts.op} limit={limit}
              filters={scope ? { [scope.slice(0, cut)]: forValue } : undefined} />
          : untouched ? 'The fields above cannot show all of this rule. You can still change how it runs.'
            : 'Choose a metric and a value to see how often the rule would have fired.'}
      </p>
      <Button size="lg" onClick={save} disabled={!untouched && !complete}>Save rule</Button>
      {onCancel && <Button variant="text" onClick={onCancel}>Cancel</Button>}
    </div>
  )
}

/** Worked out from the metric's own daily values, so it is a real count even in the preview. */
function WouldHaveFired({ metricId, op, limit, filters }: {
  metricId: string; op: RuleOp; limit: number; filters?: Record<string, string>
}) {
  // a day more than is counted: today is not over yet
  const { data, isError } = useQuery({
    ...metricValueOptions({ metric_id: metricId, window: `${RULE_DAYS + 1}d`, bucket: '1d', filters }, NO_SCOPE),
    refetchInterval: false, staleTime: 5 * 60_000,
  })
  if (isError) return <>The last {RULE_DAYS} days could not be checked.</>
  if (!data) return <>Checking the last {RULE_DAYS} days…</>
  const days = daysFired(data, op, limit)
  if (days === null) return <>There is no data from the last {RULE_DAYS} days to check.</>
  return (
    <>
      On the last {RULE_DAYS} days of data this rule would {days === 0 ? 'not have fired' : <>have fired on {days} day{days !== 1 && 's'}</>}
      {!filters && ', going by the overall figure'}.
    </>
  )
}
