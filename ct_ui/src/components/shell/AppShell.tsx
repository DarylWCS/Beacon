import type { ReactNode } from 'react'
import { LeftRail } from './LeftRail'
import type { Prefs, PrefsUpdate } from '../../types/board'

/** The page frame: the menu on the left, the open page beside it. */
export function AppShell({ page, prefs, alertsUnread, onPrefChange, onOpen, children }: {
  /** The open page, or null on a board. */
  page: string | null
  prefs: Prefs
  alertsUnread?: number
  onPrefChange: (patch: PrefsUpdate) => void
  onOpen: (page: string | null) => void
  children: ReactNode
}) {
  return (
    <div className="app-shell">
      <LeftRail page={page} alertsUnread={alertsUnread} prefs={prefs} onPrefChange={onPrefChange} onOpen={onOpen} />
      <main className="main-area">{children}</main>
    </div>
  )
}
