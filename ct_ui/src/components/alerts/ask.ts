import type { Alert } from '../../types/alert'

/** Asks Beacon about an alert, or for help with one of its next steps. */
export type AskAboutAlert = (alert: Alert, step?: string) => void

/** Reading an alert already does these, so they are not steps to suggest. */
const NOT_STEPS = new Set(['Acknowledge', 'Dismiss'])

export function alertSteps(a: Alert): string[] {
  return a.detail.actions.filter((action) => !NOT_STEPS.has(action))
}

/** The question that starts the chat about an alert. Nothing carries a step out: Beacon is
 *  asked to help with it. */
export function alertQuestion(a: Alert, step?: string): string {
  const summary = a.detail.summary.length > 500 ? a.detail.summary.slice(0, 500) + '…' : a.detail.summary
  const ask = step ? `Help me with this next step: “${step}”.` : 'What is behind it, and what should I do next?'
  return `About the alert “${a.title}” (${a.meta}): ${summary} ${ask}`
}
