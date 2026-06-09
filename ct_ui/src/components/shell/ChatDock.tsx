import { Icon } from '../ui/Icon'

export function ChatDock({ side, onCollapse }: { side: 'right' | 'left'; onCollapse: () => void }) {
  return (
    <div className="chat-dock" style={{ animation: 'fade-in .2s ease' }}>
      <aside className="chat-panel">
        <div className="chat-head">
          <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
            <span className="ai-orb"><Icon name="sparkles" size={15} stroke={2} /></span>
            <div>
              <div style={{ fontSize: 13.5, fontWeight: 600 }}>Atlas Assistant</div>
              <div style={{ fontSize: 11, color: 'var(--text-faint)' }}>Builds cards from plain language</div>
            </div>
          </div>
        </div>
        <div className="chat-scroll scroll" style={{ alignItems: 'center', justifyContent: 'center' }}>
          <div style={{ textAlign: 'center', color: 'var(--text-faint)', fontSize: 12.5, maxWidth: 220, margin: 'auto' }}>
            The assistant arrives in a later slice. For now, add cards from the board's "Add card" library.
          </div>
        </div>
      </aside>
      <button type="button" className="chat-collapse" onClick={onCollapse} aria-label="Hide assistant" title="Hide assistant">
        <Icon name={side === 'left' ? 'chevronLeft' : 'chevronRight'} size={16} />
      </button>
    </div>
  )
}
