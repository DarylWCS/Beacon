import { Icon, type IconName } from '../ui/Icon'
import { ALERTS_BOARD_ID } from '../../lib/constants'
import type { Board } from '../../types/board'

export function LeftRail({ boards, activeId, open, alertsUnread = 0, onSelect, onNewBoard }: {
  boards: Board[]
  activeId: string
  open: boolean
  alertsUnread?: number
  onSelect: (id: string) => void
  onNewBoard: () => void
}) {
  return (
    <nav className="rail" data-open={open}>
      <button
        type="button"
        className={'rail-item' + (activeId === ALERTS_BOARD_ID ? ' active' : '')}
        onClick={() => onSelect(ALERTS_BOARD_ID)}
      >
        <Icon name="bell" size={16} />
        <span style={{ flex: 1, textAlign: 'left' }}>Alerts</span>
        {alertsUnread > 0 && <span className="rail-alert-badge">{alertsUnread}</span>}
      </button>
      <div className="rail-section eyebrow" style={{ marginTop: 6 }}>Boards</div>
      <div className="rail-list scroll">
        {boards.map((b) => (
          <button key={b.id} type="button" className={'rail-item' + (b.id === activeId ? ' active' : '')} onClick={() => onSelect(b.id)}>
            <Icon name={b.icon as IconName} size={16} />
            <span style={{ flex: 1, textAlign: 'left', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{b.name}</span>
            <span className="rail-count">{b.cards.length}</span>
          </button>
        ))}
        <button type="button" className="rail-add" onClick={onNewBoard}><Icon name="plus" size={15} />New board</button>
      </div>
      <div className="rail-foot">
        <div className="rail-section eyebrow">Pinned</div>
        {/* decorative placeholders (per design 01) */}
        <button type="button" className="rail-item"><Icon name="star" size={16} />Exec summary</button>
        <button type="button" className="rail-item"><Icon name="inbox" size={16} />Shared with me</button>
      </div>
    </nav>
  )
}
