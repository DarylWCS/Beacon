import { Icon, type IconName } from '../ui/Icon'
import type { Board } from '../../types/board'

export function LeftRail({ boards, activeId, open, onSelect, onNewBoard }: {
  boards: Board[]
  activeId: string
  open: boolean
  onSelect: (id: string) => void
  onNewBoard: () => void
}) {
  return (
    <nav className="rail" data-open={open}>
      <div className="rail-section eyebrow">Boards</div>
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
