import { Sparkline } from '../charts/Sparkline'
import { sevOf } from './severity'
import type { Alert } from '../../types/alert'

/** Reading an alert already does these, so they are not steps to suggest. */
const NOT_STEPS = new Set(['Acknowledge', 'Dismiss'])

/** The question "Ask Beacon about this" sends. */
export function alertQuestion(a: Alert): string {
  const summary = a.detail.summary.length > 500 ? a.detail.summary.slice(0, 500) + '…' : a.detail.summary
  return `About the alert “${a.title}” (${a.meta}): ${summary} What is behind it, and what should I do next?`
}

/** One alert in full: beside the list on the Alerts page, in a drawer elsewhere. */
export function AlertDetail({ alert, onAsk }: { alert: Alert; onAsk: (alert: Alert) => void }) {
  const s = sevOf(alert.sev)
  const { summary, stats, series, seriesLabel, actions } = alert.detail
  // The nightly checks have no history and send zeros. Their first figure is only one of
  // several counts, so it is not made the headline either.
  const hasTrend = series.length > 1 && series.some((v) => v !== 0)
  const [lead, rest] = hasTrend ? [stats[0], stats.slice(1)] : [undefined, stats]
  const steps = actions.filter((a) => !NOT_STEPS.has(a))
  return (
    <div className="alert-detail">
      <div className="alert-meta">
        <span className="pill" style={{ background: s.bg, color: s.fg }}>{s.label}</span>
        {alert.time} · {alert.meta}
      </div>
      <h2>{alert.title}</h2>
      {lead && (
        <div className="alert-lead">
          <span className="alert-number tnum">{lead[1]}</span>
          <span>{lead[0]}</span>
        </div>
      )}
      <p>{summary}</p>
      {hasTrend && (
        <figure>
          <Sparkline values={series} w={400} h={120} fluid strokeW={3.5} area="var(--accent-soft)" />
          <figcaption>{seriesLabel}</figcaption>
        </figure>
      )}
      {rest.length > 0 && (
        <dl className="alert-stats">
          {rest.map(([k, v]) => <div key={k}><dt>{k}</dt><dd className="tnum">{v}</dd></div>)}
        </dl>
      )}
      {steps.length > 0 && (
        <section className="alert-steps">
          <h3>Suggested next steps</h3>
          <ul>{steps.map((a) => <li key={a}>{a}</li>)}</ul>
        </section>
      )}
      <button type="button" className="btn-primary" onClick={() => onAsk(alert)}>Ask Beacon about this</button>
    </div>
  )
}
