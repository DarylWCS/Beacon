import { useRef, useState, type ReactNode } from 'react'
import { Icon } from '../ui/Icon'
import { IconButton } from '../ui/IconButton'
import { SettingsPopover } from './SettingsPopover'
import type { Prefs, PrefsUpdate } from '../../types/board'

export function TopNav({
  prefs, onPrefChange, onToggleRail, onToggleChat, onOpenChat, chatOpen, alertsSlot,
}: {
  prefs: Prefs
  onPrefChange: (patch: PrefsUpdate) => void
  onToggleRail: () => void
  onToggleChat: () => void
  onOpenChat: () => void
  chatOpen: boolean
  alertsSlot?: ReactNode
}) {
  const [settingsOpen, setSettingsOpen] = useState(false)
  const settingsAnchor = useRef<HTMLDivElement>(null)
  return (
    <header className="topnav">
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, minWidth: 0 }}>
        <IconButton name="layers" label="Toggle boards" onClick={onToggleRail} />
        <div className="brand">
          <span className="brand-mark">A</span>
          <span className="brand-name">Atlas<span style={{ color: 'var(--text-faint)', fontWeight: 500 }}> Ops</span></span>
        </div>
      </div>

      <button type="button" className="cmd-bar" onClick={onOpenChat}>
        <Icon name="sparkles" size={15} style={{ color: 'var(--accent)' }} />
        <span>Ask Atlas to build a card, or search…</span>
        <span className="kbd">⌘K</span>
      </button>

      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
        {/* search is wired in a later slice */}
        <IconButton name="search" label="Search" />
        {alertsSlot /* Plan 6 supplies the AlertsBell */}
        <div ref={settingsAnchor} style={{ position: 'relative' }}>
          <IconButton name="settings" label="Settings" onClick={() => setSettingsOpen((o) => !o)} />
          {settingsOpen && (
            <SettingsPopover prefs={prefs} triggerRef={settingsAnchor}
              onChange={onPrefChange} onClose={() => setSettingsOpen(false)} />
          )}
        </div>
        <button type="button" className={'chat-toggle' + (chatOpen ? ' on' : '')} onClick={onToggleChat} title="Assistant" aria-label="Assistant" aria-pressed={chatOpen}>
          <Icon name="sparkles" size={15} stroke={2} />
          <span>Assistant</span>
        </button>
        <div className="avatar" title="Maya Okafor · Operations Manager">MO</div>
      </div>
    </header>
  )
}
