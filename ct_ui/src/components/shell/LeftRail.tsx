import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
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

function GroupRow({ group, boards, activeId, groups, h }: {
  group: BoardGroup; boards: Board[]; activeId: string; groups: BoardGroup[]; h: RailHandlers
}) {
  const [open, setOpen] = useState(false)
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null)
  const [menu, setMenu] = useState(false)
  const [renaming, setRenaming] = useState(false)
  const [confirmDel, setConfirmDel] = useState(false)
  const selectRef = useRef<HTMLButtonElement>(null)
  const flyoutRef = useRef<HTMLDivElement>(null)
  const menuAnchor = useRef<HTMLDivElement>(null)

  const closeMenu = () => { setMenu(false); setConfirmDel(false) }
  const commit = (v: string) => {
    const name = v.trim()
    if (name && name !== group.name) h.onRenameGroup(group.id, name)
    setRenaming(false)
  }
  const toggleFlyout = () => {
    if (open) { setOpen(false); return }
    const r = selectRef.current?.getBoundingClientRect()
    if (r) setPos({ left: r.right + 6, top: r.top })
    setOpen(true)
  }

  // dismiss the flyout on outside click / Escape (it lives in a portal)
  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => {
      const t = e.target as Node
      if (flyoutRef.current?.contains(t) || selectRef.current?.contains(t)) return
      setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', onDown, true)
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('mousedown', onDown, true); document.removeEventListener('keydown', onKey) }
  }, [open])

  // selecting a board from the flyout also closes the flyout
  const flyoutH: RailHandlers = { ...h, onSelect: (id) => { h.onSelect(id); setOpen(false) } }

  return (
    <div className="rail-item rail-row rail-group-head">
      {renaming ? (
        <InlineRename value={group.name} onCommit={commit} onCancel={() => setRenaming(false)} />
      ) : (
        <button ref={selectRef} type="button" className={'rail-row-select' + (open ? ' open' : '')} onClick={toggleFlyout}>
          <Icon name="folder" size={16} />
          <span className="label">{group.name}</span>
          <span className="rail-count">{boards.length}</span>
          <Icon name="chevronRight" size={14} />
        </button>
      )}
      <div ref={menuAnchor} style={{ position: 'relative', flex: 'none' }}>
        <button type="button" className="rail-row-menu" aria-label={`Group options: ${group.name}`} onClick={() => setMenu((m) => !m)}>
          <Icon name="more" size={16} />
        </button>
        {menu && (
          <Popover onClose={closeMenu} triggerRef={menuAnchor} className="menu-pop">
            <button type="button" onClick={() => { setRenaming(true); closeMenu() }}><Icon name="notes" size={15} />Rename group</button>
            {DIVIDER}
            <button type="button" className="danger" onClick={() => (confirmDel ? (h.onDeleteGroup(group.id), closeMenu()) : setConfirmDel(true))}>
              <Icon name="trash" size={15} />{confirmDel ? 'Delete group (keeps boards)' : 'Delete group'}
            </button>
          </Popover>
        )}
      </div>
      {open && pos && createPortal(
        <div ref={flyoutRef} className="rail-flyout" role="menu" style={{ left: pos.left, top: pos.top, animation: 'pop-in .14s ease' }}>
          <div className="rail-flyout-head">{group.name}</div>
          {boards.length === 0
            ? <div className="rail-flyout-empty">No boards in this group yet.</div>
            : boards.map((b) => <BoardRow key={b.id} board={b} activeId={activeId} groups={groups} h={flyoutH} />)}
        </div>,
        document.body,
      )}
    </div>
  )
}

export function LeftRail({
  boards, groups = [], activeId, open, alertsUnread = 0,
  onSelect, onNewBoard, onNewGroup, onExamplesBoard, onQuestionsBoard, onRenameBoard, onDeleteBoard, onMoveBoard, onRenameGroup, onDeleteGroup,
}: {
  boards: Board[]
  groups?: BoardGroup[]
  activeId: string
  open: boolean
  alertsUnread?: number
  onSelect: (id: string) => void
  onNewBoard: () => void
  onNewGroup: () => void
  /** Opens (making it the first time) the board with one card of each chart type. */
  onExamplesBoard?: () => void
  /** Creates (once) the board of example AI question cards. */
  onQuestionsBoard?: () => void
  onRenameBoard: (id: string, name: string) => void
  onDeleteBoard: (id: string) => void
  onMoveBoard: (id: string, groupId: string | null) => void
  onRenameGroup: (id: string, name: string) => void
  onDeleteGroup: (id: string) => void
}) {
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
          <GroupRow key={g.id} group={g} boards={inGroup(g.id)} activeId={activeId} groups={groups} h={h} />
        ))}
        {ungrouped.map((b) => <BoardRow key={b.id} board={b} activeId={activeId} groups={groups} h={h} />)}
        <button type="button" className="rail-add" onClick={onNewBoard}><Icon name="plus" size={15} />New board</button>
        <button type="button" className="rail-add" onClick={onNewGroup}><Icon name="folder" size={15} />New group</button>
        {onExamplesBoard && (
          <button type="button" className="rail-add" onClick={onExamplesBoard}><Icon name="grid" size={15} />Chart examples</button>
        )}
        {onQuestionsBoard && (
          <button type="button" className="rail-add" onClick={onQuestionsBoard}><Icon name="sparkles" size={15} />Question examples</button>
        )}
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
