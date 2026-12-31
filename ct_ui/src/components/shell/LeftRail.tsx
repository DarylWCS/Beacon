import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { BeaconMark } from '../ui/BeaconMark'
import { Icon, type IconName } from '../ui/Icon'
import { Popover } from '../ui/Popover'
import { SettingsPopover } from './SettingsPopover'
import { ALERTS_BOARD_ID, CHAT_PAGE_ID } from '../../lib/constants'
import type { Board, BoardGroup, Prefs, PrefsUpdate } from '../../types/board'

interface RailHandlers {
  onSelect: (id: string) => void
  onRenameBoard: (id: string, name: string) => void
  onDeleteBoard: (id: string) => void
  onMoveBoard: (id: string, groupId: string | null) => void
  onRenameGroup: (id: string, name: string) => void
  onDeleteGroup: (id: string) => void
}

/** .rail-flyout's width in shell.css. */
const FLYOUT_W = 232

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
            {groups.length > 0 && <div style={{ fontSize: 12, fontWeight: 500, color: 'var(--text-faint)', padding: '6px 10px 2px' }}>Move to group</div>}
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
    if (r) {
      // beside the row, or under it where there is no room beside (a phone)
      const fits = r.right + 6 + FLYOUT_W <= window.innerWidth
      setPos(fits ? { left: r.right + 6, top: r.top } : { left: r.left, top: r.bottom + 4 })
    }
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
  boards, groups = [], activeId, open, alertsUnread = 0, prefs, onPrefChange,
  onShowBoards, onToggleBoards,
  onSelect, onNewBoard, onNewGroup, onExamplesBoard, onQuestionsBoard, onRenameBoard, onDeleteBoard, onMoveBoard, onRenameGroup, onDeleteGroup,
}: {
  boards: Board[]
  groups?: BoardGroup[]
  activeId: string
  /** Whether the list of boards under Boards is showing. The menu itself always is. */
  open: boolean
  alertsUnread?: number
  prefs: Prefs
  onPrefChange: (patch: PrefsUpdate) => void
  /** Goes back to the board that was last open. */
  onShowBoards: () => void
  onToggleBoards: () => void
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
  const [settingsOpen, setSettingsOpen] = useState(false)
  const settingsAnchor = useRef<HTMLDivElement>(null)
  const h: RailHandlers = { onSelect, onRenameBoard, onDeleteBoard, onMoveBoard, onRenameGroup, onDeleteGroup }
  const inGroup = (gid: string) => boards.filter((b) => b.group_id === gid)
  const ungrouped = boards.filter((b) => !b.group_id)
  const onAlerts = activeId === ALERTS_BOARD_ID
  const onChat = activeId === CHAT_PAGE_ID
  const onBoards = !onAlerts && !onChat

  return (
    <nav className="rail" aria-label="Main">
      <div className="brand">
        <BeaconMark size={32} decorative />
        <span className="brand-name">Beacon</span>
      </div>

      <div className="rail-menu">
        <div className={'nav-item nav-split' + (onBoards ? ' active' : '')}>
          <button type="button" className="nav-main" onClick={onShowBoards} aria-current={onBoards ? 'page' : undefined}>
            <Icon name="grid" size={18} /><span>Boards</span>
          </button>
          <button type="button" className="nav-expand" onClick={onToggleBoards} aria-expanded={open}
            aria-label="Board list" title={open ? 'Hide the board list' : 'Show the board list'}>
            <Icon name={open ? 'chevronDown' : 'chevronRight'} size={16} />
          </button>
        </div>
        {open && (
          <div className="rail-list scroll">
            {groups.map((g) => (
              <GroupRow key={g.id} group={g} boards={inGroup(g.id)} activeId={activeId} groups={groups} h={h} />
            ))}
            {ungrouped.map((b) => <BoardRow key={b.id} board={b} activeId={activeId} groups={groups} h={h} />)}
            <button type="button" className="rail-add" onClick={onNewBoard}><Icon name="plus" size={15} />New board</button>
            <button type="button" className="rail-add" onClick={onNewGroup}><Icon name="folder" size={15} />New group</button>
            {onExamplesBoard && (
              <button type="button" className="rail-add" onClick={onExamplesBoard}><Icon name="bar" size={15} />Chart examples</button>
            )}
            {onQuestionsBoard && (
              <button type="button" className="rail-add" onClick={onQuestionsBoard}><Icon name="sparkles" size={15} />Question examples</button>
            )}
          </div>
        )}

        <button type="button" className={'nav-item' + (onChat ? ' active' : '')} onClick={() => onSelect(CHAT_PAGE_ID)}
          aria-current={onChat ? 'page' : undefined}>
          <Icon name="chat" size={18} /><span>Chat</span>
        </button>
        <button type="button" className={'nav-item' + (onAlerts ? ' active' : '')} onClick={() => onSelect(ALERTS_BOARD_ID)}
          aria-current={onAlerts ? 'page' : undefined}
          aria-label={alertsUnread > 0 ? `Alerts, ${alertsUnread} unread` : 'Alerts'}>
          <Icon name="bell" size={18} /><span>Alerts</span>
          {alertsUnread > 0 && <span className="rail-alert-badge">{alertsUnread}</span>}
        </button>
        {/* no screen or API yet (step 8) */}
        <button type="button" className="nav-item" disabled>
          <Icon name="sparkles" size={18} /><span>AI rules</span><span className="nav-soon">Soon</span>
        </button>
      </div>

      <div ref={settingsAnchor} className="rail-foot">
        <div className="avatar" title="Maya Okafor · Operations Manager">MO</div>
        <button type="button" className="nav-item" onClick={() => setSettingsOpen((o) => !o)}
          aria-haspopup="dialog" aria-expanded={settingsOpen}>
          <Icon name="settings" size={18} /><span>Settings</span>
        </button>
        {settingsOpen && (
          <SettingsPopover prefs={prefs} triggerRef={settingsAnchor}
            onChange={onPrefChange} onClose={() => setSettingsOpen(false)} />
        )}
      </div>
    </nav>
  )
}
