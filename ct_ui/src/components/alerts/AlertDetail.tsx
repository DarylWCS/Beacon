import { Sparkline } from '../charts/Sparkline'
import { Button } from '../ui/Button'
import { Pill } from '../ui/Pill'
import { alertSteps, type AskAboutAlert } from './ask'
import { sevOf } from './severity'
import type { Alert } from '../../types/alert'

/** One alert in full: beside the list on the Alerts page, in a drawer where that is narrow. */
export function AlertDetail({ alert, onAsk }: { alert: Alert; onAsk: AskAboutAlert }) {
  const s = sevOf(alert.sev)
  const { summary, stats, series, seriesLabel } = alert.detail
  // The nightly checks have no history and send zeros. Their first figure is only one of
  // several counts, so it is not made the headline either.
  const hasTrend = series.length > 1 && series.some((v) => v !== 0)
  const [lead, rest] = hasTrend ? [stats[0], stats.slice(1)] : [undefined, stats]
  const steps = alertSteps(alert)
  return (
    <div className="alert-detail">
      <div className="alert-meta"><Pill tone={s.tone}>{s.label}</Pill>{alert.time} · {alert.meta}</div>
      <h2>{alert.title}</h2>
      {lead && (
        <div className="alert-lead">
          <span className="alert-number tnum" style={{ color: s.color }}>{lead[1]}</span>
          <span>{lead[0]}</span>
        </div>
      )}
      <p>{summary}</p>
      {hasTrend && (
        <figure>
          <Sparkline values={series} w={400} h={110} fluid strokeW={3} area="var(--accent-soft)" />
          <figcaption>{seriesLabel}</figcaption>
        </figure>
      )}
      {rest.length > 0 && (
        <dl className="alert-stats">
          {rest.map(([k, v]) => <div key={k}><dt>{k}</dt><dd className="tnum">{v}</dd></div>)}
        </dl>
      )}
      <section className="alert-steps">
        {steps.length > 0 && <h3>Choose a next step</h3>}
        {steps.map((step, i) => (
          <Button key={step} size="lg" variant={i === 0 ? 'primary' : 'outline'} onClick={() => onAsk(alert, step)}>{step}</Button>
        ))}
        <Button variant="text" onClick={() => onAsk(alert)}>Ask Beacon about this</Button>
      </section>
    </div>
  )
}
