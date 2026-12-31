import { useRef, useState } from 'react'
import { BeaconMark } from '../ui/BeaconMark'
import { SettingsPopover } from './SettingsPopover'
import { ALERTS_BOARD_ID, BRIEFING_PAGE_ID, CHAT_PAGE_ID, RULES_PAGE_ID } from '../../lib/constants'
import type { Prefs, PrefsUpdate } from '../../types/board'

/** No API returns the signed-in user yet. */
const USER = { name: 'Maya Okafor', initials: 'MO' }

/** `null` is Boards: the board that was last open. */
const ITEMS: { page: string | null; label: string }[] = [
  { page: BRIEFING_PAGE_ID, label: 'Briefing' },
  { page: null, label: 'Boards' },
  { page: CHAT_PAGE_ID, label: 'Chat' },
  { page: ALERTS_BOARD_ID, label: 'Alerts' },
  { page: RULES_PAGE_ID, label: 'AI rules' },
]

/** The menu: a narrow column in the user's colour, words only. */
export function LeftRail({ page, alertsUnread = 0, prefs, onPrefChange, onOpen }: {
  /** The open page, or null on a board. */
  page: string | null
  alertsUnread?: number
  prefs: Prefs
  onPrefChange: (patch: PrefsUpdate) => void
  onOpen: (page: string | null) => void
}) {
  const [settingsOpen, setSettingsOpen] = useState(false)
  const settingsAnchor = useRef<HTMLDivElement>(null)

  return (
    <nav className="rail" aria-label="Main">
      <BeaconMark size={40} bare />
      <div className="rail-menu">
        {ITEMS.map((item) => {
          const unread = item.page === ALERTS_BOARD_ID && alertsUnread > 0
          return (
            <button key={item.label} type="button" className="rail-item"
              aria-current={item.page === page ? 'page' : undefined}
              aria-label={unread ? `Alerts, ${alertsUnread} unread` : undefined}
              onClick={() => onOpen(item.page)}>
              {unread ? `Alerts · ${alertsUnread}` : item.label}
            </button>
          )
        })}
      </div>
      <div ref={settingsAnchor} className="rail-foot">
        <button type="button" className="rail-user" aria-label="Settings" title={`${USER.name} · Settings`}
          aria-haspopup="dialog" aria-expanded={settingsOpen} onClick={() => setSettingsOpen((o) => !o)}>
          <span>{USER.initials}</span>
        </button>
        {settingsOpen && (
          <SettingsPopover prefs={prefs} triggerRef={settingsAnchor}
            onChange={onPrefChange} onClose={() => setSettingsOpen(false)} />
        )}
      </div>
    </nav>
  )
}
