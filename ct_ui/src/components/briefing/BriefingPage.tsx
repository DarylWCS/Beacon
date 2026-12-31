import { useState, type FormEvent } from 'react'
import { useAlerts } from '../../hooks/useAlerts'
import { countWord } from '../../lib/countWord'
import { alertSteps, type AskAboutAlert } from '../alerts/ask'
import { ActionRow } from '../ui/ActionRow'
import { Button } from '../ui/Button'
import { PageHead } from '../ui/PageHead'
import { RuleList } from '../ui/RuleList'
import { Statement } from '../ui/Statement'
import { BriefingFigures } from './BriefingFigures'
import type { Alert } from '../../types/alert'
import type { Board } from '../../types/board'

/** Decisions listed before the reader has to open the Alerts page. */
const SHOWN = 5

const DAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']
const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']

function partOfDay(now: Date): 'morning' | 'afternoon' | 'evening' {
  const h = now.getHours()
  return h < 12 ? 'morning' : h < 17 ? 'afternoon' : 'evening'
}

function waitingText(n: number): string {
  if (n === 0) return 'Nothing needs a decision.'
  return n === 1 ? 'One decision is waiting.' : `${countWord(n)} decisions are waiting.`
}

/** What Beacon opens on: the alerts that need a decision, and the key figures beside them. */
export function BriefingPage({ board, onAskAbout, onAsk, onOpenAlert, onViewAlerts }: {
  /** The board last open: its KPI cards are the key figures. */
  board: Board
  onAskAbout: AskAboutAlert
  /** Starts a chat with a question of the reader's own. */
  onAsk: (text: string) => void
  onOpenAlert: (alert: Alert) => void
  onViewAlerts: () => void
}) {
  const { data, isError } = useAlerts()
  const [text, setText] = useState('')
  const now = new Date()
  const part = partOfDay(now)
  // Read or not: reading an alert is not deciding it.
  const waiting = data?.filter((a) => a.sev === 'high' || a.sev === 'med') ?? []

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (text.trim()) onAsk(text)
  }

  return (
    <div className="briefing scroll">
      <div className="page-main scroll">
        <PageHead size={46}
          label={`${DAYS[now.getDay()]} ${now.getDate()} ${MONTHS[now.getMonth()]} · ${part} briefing`}
          title={`Good ${part}.${data ? ` ${waitingText(waiting.length)}` : ''}`} />
        {!data && <p className="page-note">{isError ? 'Alerts are unavailable. Try again in a moment.' : 'Loading…'}</p>}
        {waiting.length > 0 && (
          <RuleList ordered>
            {waiting.slice(0, SHOWN).map((a, i) => (
              <li key={a.id} className="decision">
                <span className="decision-number" aria-hidden="true">{i + 1}</span>
                <div className="decision-body">
                  <button type="button" className="decision-open" onClick={() => onOpenAlert(a)}>
                    <Statement as="span" text={a.title} />
                  </button>
                  <p className="decision-meta">{a.meta} · {a.detail.summary}</p>
                  <ActionRow labels={alertSteps(a)} onAction={(step) => onAskAbout(a, step)} />
                </div>
              </li>
            ))}
          </RuleList>
        )}
        {waiting.length > SHOWN && <Button variant="text" className="briefing-all" onClick={onViewAlerts}>See all alerts</Button>}
        <form className="follow-up" onSubmit={submit}>
          <input type="text" aria-label="Ask a follow-up" placeholder="Ask a follow-up about today"
            value={text} onChange={(e) => setText(e.target.value)} />
          <Button type="submit" variant="dark">Ask Beacon</Button>
        </form>
      </div>
      <BriefingFigures board={board} />
    </div>
  )
}
