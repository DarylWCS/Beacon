import type { ReactNode } from 'react'
import { Icon } from '../ui/Icon'

export function ChatDock({ side, onCollapse, children }: {
  side: 'right' | 'left'
  onCollapse: () => void
  children?: ReactNode
}) {
  return (
    <div className="chat-dock" style={{ animation: 'fade-in .2s ease' }}>
      <aside className="chat-panel">
        <div className="chat-head">
          <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
            <span className="ai-orb"><Icon name="sparkles" size={15} stroke={2} /></span>
            <div>
              <div style={{ fontSize: 13.5, fontWeight: 600 }}>Beacon Assistant</div>
              <div style={{ fontSize: 11, color: 'var(--text-faint)' }}>Builds cards from plain language</div>
            </div>
          </div>
        </div>
        {children}
      </aside>
      <button type="button" className="chat-collapse" onClick={onCollapse} aria-label="Hide assistant" title="Hide assistant">
        <Icon name={side === 'left' ? 'chevronLeft' : 'chevronRight'} size={16} />
      </button>
    </div>
  )
}
