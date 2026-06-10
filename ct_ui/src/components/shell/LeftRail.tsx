import { useRef, useState } from 'react'
import { Icon, type IconName } from '../ui/Icon'
import { Popover } from '../ui/Popover'
import { ALERTS_BOARD_ID } from '../../lib/constants'
import type { Board, BoardGroup } from '../../types/board'

interface RailHandlers {
  onSelect: (id: string) => void
  onRenameBoard: (id: string, name: string) => void
  onDeleteBoard: (id: string) => void
  onMoveBoard: (id: string, groupId: string | null) => void
  onRenameGroup: (id: string, name: string) => void
  onDeleteGroup: (id: string) => void
}

const DIVIDER = <div style={{ height: 1, background: 'var(--border)', margin: '4px 0' }} />

function InlineRename({ value, onCommit, onCancel }: { value: string; onCommit: (v: string) => void; onCancel: () => void }) {
  const [text, setText] = useState(value)
  return (
    <input
      autoFocus className="rail-rename-input" value={text}
      onChange={(e) => setText(e.target.value)}
      onBlur={() => onCommit(text)}
      onKeyDown={(e) => {
        if (e.key === 'Enter') { e.preventDefault(); onCommit(text) }
        else if (e.key === 'Escape') { e.preventDefault(); onCancel() }
      }}
    />
  )
}

function BoardRow({ board, activeId, groups, h }: { board: Board; activeId: string; groups: BoardGroup[]; h: RailHandlers }) {
  const [menu, setMenu] = useState(false)
  const [renaming, setRenaming] = useState(false)
  const [confirmDel, setConfirmDel] = useState(false)
  const anchor = useRef<HTMLDivElement>(null)
  const closeMenu = () => { setMenu(false); setConfirmDel(false) }
  const commit = (v: string) => {
    const name = v.trim()
    if (name && name !== board.name) h.onRenameBoard(board.id, name)
    setRenaming(false)
  }

  return (
    <div className={'rail-item rail-row' + (board.id === activeId ? ' active' : '')}>
      {renaming ? (
        <InlineRename value={board.name} onCommit={commit} onCancel={() => setRenaming(false)} />
      ) : (
        <button type="button" className="rail-row-select" onClick={() => h.onSelect(board.id)}>
          <Icon name={board.icon as IconName} size={16} />
          <span className="label">{board.name}</span>
          <span className="rail-count">{board.cards.length}</span>
        </button>
      )}
      <div ref={anchor} style={{ position: 'relative', flex: 'none' }}>
        <button type="button" className="rail-row-menu" aria-label={`Board options: ${board.name}`} onClick={() => setMenu((m) => !m)}>
          <Icon name="more" size={16} />
        </button>
        {menu && (
          <Popover onClose={closeMenu} triggerRef={anchor} className="menu-pop">
            <button type="button" onClick={() => { setRenaming(true); closeMenu() }}><Icon name="notes" size={15} />Rename</button>
            {groups.length > 0 && <div className="eyebrow" style={{ fontSize: 10.5, color: 'var(--text-faint)', padding: '6px 10px 2px' }}>Move to group</div>}
            {groups.map((g) => (
              <button key={g.id} type="button" disabled={g.id === board.group_id}
                onClick={() => { h.onMoveBoard(board.id, g.id); closeMenu() }}>
                <Icon name="folder" size={15} />{g.name}
              </button>
            ))}
            {board.group_id && (
              <button type="button" onClick={() => { h.onMoveBoard(board.id, null); closeMenu() }}>
                <Icon name="inbox" size={15} />Remove from group
              </button>
            )}
            {DIVIDER}
            <button type="button" className="danger" onClick={() => (confirmDel ? (h.onDeleteBoard(board.id), closeMenu()) : setConfirmDel(true))}>
              <Icon name="trash" size={15} />{confirmDel ? 'Click to confirm' : 'Delete'}
            </button>
          </Popover>
        )}
      </div>
    </div>
  )
}

function GroupHead({ group, count, collapsed, onToggle, h }: {
  group: BoardGroup; count: number; collapsed: boolean; onToggle: () => void; h: RailHandlers
}) {
  const [menu, setMenu] = useState(false)
  const [renaming, setRenaming] = useState(false)
  const [confirmDel, setConfirmDel] = useState(false)
  const anchor = useRef<HTMLDivElement>(null)
  const closeMenu = () => { setMenu(false); setConfirmDel(false) }
  const commit = (v: string) => {
    const name = v.trim()
    if (name && name !== group.name) h.onRenameGroup(group.id, name)
    setRenaming(false)
  }

  return (
    <div className="rail-item rail-row rail-group-head">
      {renaming ? (
        <InlineRename value={group.name} onCommit={commit} onCancel={() => setRenaming(false)} />
      ) : (
        <button type="button" className="rail-row-select" onClick={onToggle}>
          <Icon name={collapsed ? 'chevronRight' : 'chevronDown'} size={14} />
          <Icon name="folder" size={16} />
          <span className="label">{group.name}</span>
          <span className="rail-count">{count}</span>
        </button>
      )}
      <div ref={anchor} style={{ position: 'relative', flex: 'none' }}>
        <button type="button" className="rail-row-menu" aria-label={`Group options: ${group.name}`} onClick={() => setMenu((m) => !m)}>
          <Icon name="more" size={16} />
        </button>
        {menu && (
          <Popover onClose={closeMenu} triggerRef={anchor} className="menu-pop">
            <button type="button" onClick={() => { setRenaming(true); closeMenu() }}><Icon name="notes" size={15} />Rename group</button>
            {DIVIDER}
            <button type="button" className="danger" onClick={() => (confirmDel ? (h.onDeleteGroup(group.id), closeMenu()) : setConfirmDel(true))}>
              <Icon name="trash" size={15} />{confirmDel ? 'Delete group (keeps boards)' : 'Delete group'}
            </button>
          </Popover>
        )}
      </div>
    </div>
  )
}

export function LeftRail({
  boards, groups = [], activeId, open, alertsUnread = 0,
  onSelect, onNewBoard, onNewGroup, onRenameBoard, onDeleteBoard, onMoveBoard, onRenameGroup, onDeleteGroup,
}: {
  boards: Board[]
  groups?: BoardGroup[]
  activeId: string
  open: boolean
  alertsUnread?: number
  onSelect: (id: string) => void
  onNewBoard: () => void
  onNewGroup: () => void
  onRenameBoard: (id: string, name: string) => void
  onDeleteBoard: (id: string) => void
  onMoveBoard: (id: string, groupId: string | null) => void
  onRenameGroup: (id: string, name: string) => void
  onDeleteGroup: (id: string) => void
}) {
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({})
  const h: RailHandlers = { onSelect, onRenameBoard, onDeleteBoard, onMoveBoard, onRenameGroup, onDeleteGroup }
  const inGroup = (gid: string) => boards.filter((b) => b.group_id === gid)
  const ungrouped = boards.filter((b) => !b.group_id)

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
        {groups.map((g) => (
          <div key={g.id}>
            <GroupHead
              group={g} count={inGroup(g.id).length} collapsed={!!collapsed[g.id]}
              onToggle={() => setCollapsed((c) => ({ ...c, [g.id]: !c[g.id] }))} h={h}
            />
            {!collapsed[g.id] && (
              <div className="rail-group-children">
                {inGroup(g.id).map((b) => <BoardRow key={b.id} board={b} activeId={activeId} groups={groups} h={h} />)}
              </div>
            )}
          </div>
        ))}
        {ungrouped.map((b) => <BoardRow key={b.id} board={b} activeId={activeId} groups={groups} h={h} />)}
        <button type="button" className="rail-add" onClick={onNewBoard}><Icon name="plus" size={15} />New board</button>
        <button type="button" className="rail-add" onClick={onNewGroup}><Icon name="folder" size={15} />New group</button>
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
