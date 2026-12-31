import { useState } from 'react'
import { useAlerts, useMarkAllRead, useMarkRead } from '../../hooks/useAlerts'
import { useMediaQuery } from '../../hooks/useMediaQuery'
import { countWord } from '../../lib/countWord'
import { Button } from '../ui/Button'
import { Chip } from '../ui/Chip'
import { PageHead } from '../ui/PageHead'
import { Pill } from '../ui/Pill'
import { RuleList } from '../ui/RuleList'
import { SidePanel } from '../ui/SidePanel'
import { AlertDetail } from './AlertDetail'
import type { AskAboutAlert } from './ask'
import { SEV, needsDecision, sevOf } from './severity'
import type { Alert } from '../../types/alert'

const FILTERS = [
  { key: 'all', label: 'All' },
  ...(['high', 'med', 'low'] as const).map((key) => ({ key, label: SEV[key].label })),
] as const

export function AlertsBoard({ onAsk, initialId = null }: {
  onAsk: AskAboutAlert
  /** The alert to open on, when another page linked to one. */
  initialId?: string | null
}) {
  const { data, isError } = useAlerts()
  const markRead = useMarkRead()
  const markAllRead = useMarkAllRead()
  const [filter, setFilter] = useState<(typeof FILTERS)[number]['key']>('all')
  const [openId, setOpenId] = useState(initialId)
  // Below this the detail is a drawer (SidePanel), so nothing is open until it is picked.
  const narrow = useMediaQuery('(max-width: 1100px)')

  if (!data) {
    return (
      <div className="page-main scroll">
        <PageHead label="Alerts" title={isError ? 'Alerts are unavailable.' : 'Loading…'} />
        {isError && <p className="page-note">Try again in a moment.</p>}
      </div>
    )
  }

  const unread = data.filter((a) => a.unread).length
  const waiting = data.filter(needsDecision).length
  const shown = data.filter((a) => filter === 'all' || (a.sev in SEV ? a.sev : 'low') === filter)
  const picked = shown.find((a) => a.id === openId)
  // Beside the list there is always one to read. Only picking an alert marks it read.
  const open = narrow ? picked : picked ?? shown[0]

  const pick = (a: Alert) => {
    setOpenId(a.id)
    if (a.unread) markRead.mutate(a.id)
  }

  return (
    <>
      <div className="page-main scroll">
        <PageHead
          label={`Alerts · ${data.length} alert${data.length !== 1 ? 's' : ''} · ${unread} unread`}
          title={`${countWord(waiting)} ${waiting === 1 ? 'alert needs' : 'alerts need'} a decision.`}
        />
        {data.length === 0 ? <p className="page-note">Alerts from your operation will appear here.</p> : (
          <>
            <div className="alerts-filters" role="group" aria-label="Show">
              {FILTERS.map((f) => (
                <Chip key={f.key} pressed={filter === f.key} onClick={() => setFilter(f.key)}>{f.label}</Chip>
              ))}
              <Button variant="text" onClick={() => markAllRead.mutate()} disabled={unread === 0}>Mark all read</Button>
            </div>
            {shown.length === 0
              ? <p className="page-note">No {FILTERS.find((f) => f.key === filter)?.label.toLowerCase()} alerts.</p>
              : (
                <RuleList>
                  {shown.map((a) => {
                    const s = sevOf(a.sev)
                    return (
                      <li key={a.id}>
                        <button type="button" className={'alert-row' + (a.unread ? ' is-unread' : '')}
                          aria-current={a.id === open?.id ? 'true' : undefined} onClick={() => pick(a)}>
                          <span className="alert-row-sev"><Pill tone={s.tone}>{s.label}</Pill></span>
                          <span className="alert-row-text">
                            <span className="alert-row-title">{a.title}</span>
                            <span className="alert-row-meta">{a.time} · {a.meta}</span>
                          </span>
                          {a.unread && <span className="alert-row-new">New</span>}
                        </button>
                      </li>
                    )
                  })}
                </RuleList>
              )}
          </>
        )}
      </div>
      {open && (
        // keyed, so another alert starts at the top of the panel
        <SidePanel key={open.id} label="Alert detail" className="alerts-side" open onClose={() => setOpenId(null)}>
          <AlertDetail alert={open} onAsk={onAsk} />
        </SidePanel>
      )}
    </>
  )
}
