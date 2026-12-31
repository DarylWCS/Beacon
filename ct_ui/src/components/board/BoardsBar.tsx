import { useRef, useState } from 'react'
import { Button } from '../ui/Button'
import { Chip } from '../ui/Chip'
import { Icon } from '../ui/Icon'
import { Popover } from '../ui/Popover'
import type { Board, BoardGroup } from '../../types/board'

/** With more boards than this, the bar shows the first MAX_CHIPS - 1 and "More". */
const MAX_CHIPS = 6

export interface BoardsBarProps {
  boards: Board[]
  groups: BoardGroup[]
  activeId: string
  onSelect: (id: string) => void
  onNewBoard: () => void
  onNewGroup: () => void
  /** Opens (making it the first time) the board with one card of each chart type. */
  onExamplesBoard: () => void
  /** Creates (once) the board of example AI question cards. */
  onQuestionsBoard: () => void
  onRenameBoard: (id: string, name: string) => void
  onDeleteBoard: (id: string) => void
  onMoveBoard: (id: string, groupId: string | null) => void
  onRenameGroup: (id: string, name: string) => void
  onDeleteGroup: (id: string) => void
}

function InlineRename({ label, value, onCommit, onCancel }: {
  label: string; value: string; onCommit: (v: string) => void; onCancel: () => void
}) {
  const [text, setText] = useState(value)
  return (
    <input
      autoFocus className="rename-input" aria-label={label} value={text}
      onChange={(e) => setText(e.target.value)}
      onBlur={() => onCommit(text)}
      onKeyDown={(e) => {
        if (e.key === 'Enter') { e.preventDefault(); onCommit(text) }
        // stops here, so Escape ends the rename without also closing the menu around it
        else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); onCancel() }
      }}
    />
  )
}

/** Creates a group or an example board: in both menus. */
function MakeItems({ bar, close }: { bar: BoardsBarProps; close: () => void }) {
  const run = (fn: () => void) => () => { fn(); close() }
  return (
    <>
      <button type="button" onClick={run(bar.onNewGroup)}><Icon name="folder" size={15} />New group</button>
      <button type="button" onClick={run(bar.onExamplesBoard)}><Icon name="bar" size={15} />Chart examples</button>
      <button type="button" onClick={run(bar.onQuestionsBoard)}><Icon name="sparkles" size={15} />Question examples</button>
    </>
  )
}

/** The open board: its name, and the menu of what can be done with it. */
function OpenBoard({ board, bar }: { board: Board; bar: BoardsBarProps }) {
  const [menu, setMenu] = useState(false)
  const [renaming, setRenaming] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const anchor = useRef<HTMLDivElement>(null)
  const close = () => { setMenu(false); setConfirming(false) }
  const rename = (v: string) => {
    const name = v.trim()
    if (name && name !== board.name) bar.onRenameBoard(board.id, name)
    setRenaming(false)
  }
  if (renaming) return <InlineRename label="Board name" value={board.name} onCommit={rename} onCancel={() => setRenaming(false)} />

  return (
    <div ref={anchor} className="open-board">
      <Chip pressed onClick={() => bar.onSelect(board.id)}>{board.name}</Chip>
      <button type="button" className="open-board-menu" aria-label={`Board options: ${board.name}`}
        aria-haspopup="menu" aria-expanded={menu} onClick={() => (menu ? close() : setMenu(true))}>
        <Icon name="more" size={16} />
      </button>
      {menu && (
        <Popover onClose={close} triggerRef={anchor} className="menu-pop boards-menu">
          <button type="button" onClick={() => { setRenaming(true); close() }}><Icon name="notes" size={15} />Rename</button>
          {bar.groups.length > 0 && <div className="menu-heading">Move to group</div>}
          {bar.groups.map((g) => (
            <button key={g.id} type="button" disabled={g.id === board.group_id}
              onClick={() => { bar.onMoveBoard(board.id, g.id); close() }}>
              <Icon name="folder" size={15} />{g.name}
            </button>
          ))}
          {board.group_id && (
            <button type="button" onClick={() => { bar.onMoveBoard(board.id, null); close() }}>
              <Icon name="inbox" size={15} />Remove from group
            </button>
          )}
          <button type="button" className="danger"
            onClick={() => (confirming ? (bar.onDeleteBoard(board.id), close()) : setConfirming(true))}>
            <Icon name="trash" size={15} />{confirming ? 'Click to confirm' : 'Delete'}
          </button>
          <hr />
          <MakeItems bar={bar} close={close} />
        </Popover>
      )}
    </div>
  )
}

/** A group's name in the More menu, with its own rename and delete. */
function GroupHeading({ group, bar }: { group: BoardGroup; bar: BoardsBarProps }) {
  const [renaming, setRenaming] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const rename = (v: string) => {
    const name = v.trim()
    if (name && name !== group.name) bar.onRenameGroup(group.id, name)
    setRenaming(false)
  }
  if (renaming) return <InlineRename label="Group name" value={group.name} onCommit={rename} onCancel={() => setRenaming(false)} />
  return (
    <div className="menu-heading menu-group">
      <span>{group.name}</span>
      <button type="button" aria-label={`Rename group: ${group.name}`} title="Rename group" onClick={() => setRenaming(true)}>
        <Icon name="notes" size={14} />
      </button>
      <button type="button" className="danger" aria-label={`Delete group: ${group.name}`} title="Delete group (keeps its boards)"
        onClick={() => (confirming ? bar.onDeleteGroup(group.id) : setConfirming(true))}>
        {confirming ? 'Click to confirm' : <Icon name="trash" size={14} />}
      </button>
    </div>
  )
}

/** The boards that have no chip, and every group with all its boards. */
function MoreMenu({ rest, bar }: { rest: Board[]; bar: BoardsBarProps }) {
  const [open, setOpen] = useState(false)
  const anchor = useRef<HTMLDivElement>(null)
  const close = () => setOpen(false)
  const loose = rest.filter((b) => !bar.groups.some((g) => g.id === b.group_id))
  const item = (b: Board) => (
    <button key={b.id} type="button" aria-current={b.id === bar.activeId ? 'true' : undefined}
      onClick={() => { bar.onSelect(b.id); close() }}>{b.name}</button>
  )
  return (
    <div ref={anchor} className="more-boards">
      <button type="button" className="chip" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        More<Icon name="chevronDown" size={14} />
      </button>
      {open && (
        <Popover onClose={close} triggerRef={anchor} className="menu-pop boards-menu">
          {bar.groups.map((g) => {
            const inGroup = bar.boards.filter((b) => b.group_id === g.id)
            return (
              <div key={g.id} role="group" aria-label={g.name}>
                <GroupHeading group={g} bar={bar} />
                {inGroup.length > 0 ? inGroup.map(item) : <p className="menu-empty">No boards in this group yet.</p>}
              </div>
            )
          })}
          {loose.length > 0 && bar.groups.length > 0 && <div className="menu-heading">Other boards</div>}
          {loose.map(item)}
          <hr />
          <MakeItems bar={bar} close={close} />
        </Popover>
      )}
    </div>
  )
}

/** The row under a board's name: every board as a chip, the open one dark. */
export function BoardsBar(bar: BoardsBarProps) {
  const { boards, groups, activeId, onSelect, onNewBoard } = bar
  let shown = boards
  if (boards.length > MAX_CHIPS) {
    shown = boards.slice(0, MAX_CHIPS - 1)
    // the open board always has its chip: it carries the board's menu
    const active = boards.find((b) => b.id === activeId)
    if (active && !shown.includes(active)) shown = [...shown.slice(0, -1), active]
  }
  const rest = boards.filter((b) => !shown.includes(b))
  return (
    <div className="boards-list" role="group" aria-label="Boards">
      {shown.map((b) => (b.id === activeId
        ? <OpenBoard key={b.id} board={b} bar={bar} />
        : <Chip key={b.id} pressed={false} onClick={() => onSelect(b.id)}>{b.name}</Chip>))}
      {(rest.length > 0 || groups.length > 0) && <MoreMenu rest={rest} bar={bar} />}
      <Button variant="text" className="new-board" onClick={onNewBoard}>New board</Button>
    </div>
  )
}
