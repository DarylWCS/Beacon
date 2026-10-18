import { StepList } from '../chat/StepList'
import { Icon } from '../ui/Icon'
import { STATUS_COLOUR, STATUS_WORD, SEVERITY_COLOUR, clockTime } from '../../lib/insight'
import type { ChatStep } from '../../types/chat'
import type { InsightBinding, InsightFigure, InsightResult } from '../../types/card'

/**
 * An AI question card: the answer to a stored question, drawn from its last run.
 *
 * The only colours are the status dot and word and the risk severity dots; everything
 * else is text, so the card reads the same in every theme. A figure the server could
 * not find in the data is dimmed with a dotted underline rather than hidden: the
 * sentence still makes sense, and the reader is told not to rely on that number.
 */
export function InsightCard({
  result, binding, running = false, steps = [], error = null, onRefresh, onReplan, onPlan, onEvidence,
}: {
  result: InsightResult | null
  binding: InsightBinding
  running?: boolean
  /** The planning trace, shown while there is no answer yet. */
  steps?: ChatStep[]
  error?: string | null
  onRefresh?: () => void
  onReplan?: () => void
  onPlan?: () => void
  onEvidence?: (finding: number) => void
}) {
  if (!result) {
    if (running) {
      return (
        <div className="insight insight-pending" data-testid="insight-planning">
          <div style={{ fontSize: 12, color: 'var(--text-faint)', marginBottom: 6 }}>
            {binding.plan_status === 'ok' ? 'Answering…' : 'Working out how to answer this…'}
          </div>
          <StepList steps={steps} />
        </div>
      )
    }
    return (
      <div className="insight insight-empty" data-testid="insight-no-answer">
        <p style={{ margin: 0, fontSize: 13, color: 'var(--text-soft)' }}>{binding.question}</p>
        {error && <p className="insight-error">{error}</p>}
        {binding.plan_status === 'ok'
          ? onRefresh && <button type="button" className="insight-link" onClick={onRefresh}>Answer now</button>
          : onPlan && <button type="button" className="insight-link" onClick={onPlan}>
              {binding.plan_status === 'failed' ? 'Re-plan' : 'Plan an answer'}</button>}
      </div>
    )
  }

  const sources = result.checked.length
  const failedSteps = result.checked.filter((c) => c.error).length
  return (
    <div className="insight" data-testid="insight-answer">
      <div className={'insight-content' + (running ? ' is-updating' : '')}>
        <StatusPill status={result.status} note={result.status_note} />
        <p className="insight-headline">{result.headline}</p>
        {result.findings.length > 0 && (
          <ul className="insight-findings">
            {result.findings.map((f, i) => (
              <li key={i}>
                <button type="button" className="insight-finding" onClick={() => onEvidence?.(i)}
                  title="Show the data behind this">
                  <span>{f.text}</span>
                  {f.figures.length > 0 && (
                    <span className="insight-figures">{f.figures.map((fig, j) => <Figure key={j} figure={fig} />)}</span>
                  )}
                </button>
              </li>
            ))}
          </ul>
        )}
        {result.risks.length > 0 && (
          <div className="insight-risks">
            {result.risks.map((r, i) => (
              <div key={i} className="insight-risk">
                <span className="insight-dot" style={{ background: SEVERITY_COLOUR[r.severity] }}
                  aria-label={`${r.severity} risk`} />
                <span>{r.text}</span>
              </div>
            ))}
          </div>
        )}
      </div>
      <div className="insight-foot">
        <span className="tnum">
          Checked {sources} source{sources === 1 ? '' : 's'}
          {failedSteps > 0 && ` (${failedSteps} failed)`}
          {result.computed_at && ` · ${clockTime(result.computed_at)}`}
        </span>
        {running && <span className="insight-updating">Updating…</span>}
        {!running && result.cap_note && <span className="insight-updating" title={result.cap_note}>Allowance used</span>}
        {!running && onRefresh && <button type="button" className="insight-link" onClick={onRefresh}>Refresh</button>}
      </div>
      {error && (
        <div className="insight-foot insight-error" role="status">
          <Icon name="alert" size={12} />
          <span style={{ minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
            title={error}>{error}</span>
          {binding.plan_status === 'failed' && onReplan &&
            <button type="button" className="insight-link" onClick={onReplan}>Re-plan</button>}
        </div>
      )}
    </div>
  )
}

function StatusPill({ status, note }: { status: InsightResult['status']; note?: string | null }) {
  return (
    <span className="insight-status" title={note ?? undefined}>
      <span className="insight-dot" style={{ background: STATUS_COLOUR[status] }} />
      <span style={{ color: STATUS_COLOUR[status] }}>{STATUS_WORD[status]}</span>
    </span>
  )
}

function Figure({ figure }: { figure: InsightFigure }) {
  const text = `${figure.value}${figure.unit && !figure.value.endsWith(figure.unit) ? ` ${figure.unit}` : ''}`
  return (
    <span className={'insight-figure tnum' + (figure.verified ? '' : ' is-unverified')}
      title={figure.verified ? figure.label : `${figure.label} — Not found in the data`}>
      {text}
    </span>
  )
}
