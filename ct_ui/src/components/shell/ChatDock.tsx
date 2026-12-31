import type { ReactNode } from 'react'
import { BeaconMark } from '../ui/BeaconMark'
import { IconButton } from '../ui/IconButton'

/** The chat beside a page. */
export function ChatDock({ onCollapse, onOpenPage, children }: {
  onCollapse: () => void
  /** Opens the same conversation as a page of its own. */
  onOpenPage?: () => void
  children?: ReactNode
}) {
  return (
    <aside className="chat-dock" aria-label="Chat" style={{ animation: 'fade-in .2s ease' }}>
      <div className="chat-head">
        <BeaconMark size={30} decorative />
        <span className="chat-head-title">Beacon Assistant</span>
        {onOpenPage && <IconButton name="expand" label="Open as a page" onClick={onOpenPage} />}
        <IconButton name="x" label="Hide assistant" onClick={onCollapse} />
      </div>
      {children}
    </aside>
  )
}
