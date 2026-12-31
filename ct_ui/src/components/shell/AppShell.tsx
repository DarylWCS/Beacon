import { useEffect, useRef, type ReactNode } from 'react'
import { LeftRail } from './LeftRail'
import { ChatDock } from './ChatDock'
import { SearchButton } from './SearchButton'
import { CHAT_PAGE_ID } from '../../lib/constants'
import type { Board, BoardGroup, Prefs, PrefsUpdate } from '../../types/board'

const noop = () => {}
const focusComposer = () => document.getElementById('chat-composer')?.focus()

export function AppShell({
  boards, groups = [], activeId, prefs, alertsUnread,
  onSelectBoard, onNewBoard, onPrefChange, onShowBoards = noop, chatPanel, children,
  onNewGroup = noop, onExamplesBoard, onQuestionsBoard, onRenameBoard = noop, onDeleteBoard = noop, onMoveBoard = noop, onRenameGroup = noop, onDeleteGroup = noop,
}: {
  boards: Board[]
  groups?: BoardGroup[]
  activeId: string
  prefs: Prefs
  alertsUnread?: number
  onSelectBoard: (id: string) => void
  onNewBoard: () => void
  onPrefChange: (patch: PrefsUpdate) => void
  onShowBoards?: () => void
  chatPanel?: ReactNode
  /** The page. It is given the search box to put in its own header. */
  children: (search: ReactNode) => ReactNode
  onNewGroup?: () => void
  onExamplesBoard?: () => void
  onQuestionsBoard?: () => void
  onRenameBoard?: (id: string, name: string) => void
  onDeleteBoard?: (id: string) => void
  onMoveBoard?: (id: string, groupId: string | null) => void
  onRenameGroup?: (id: string, name: string) => void
  onDeleteGroup?: (id: string) => void
}) {
  // The Chat page shows the conversation itself, so the dock would be a second copy of it.
  const docked = prefs.chat_open && activeId !== CHAT_PAGE_ID

  // Search opens the chat and types into it. The dock mounts a moment later, so the
  // focus waits for it.
  const wantsFocus = useRef(false)
  useEffect(() => {
    if (prefs.chat_open && wantsFocus.current) focusComposer()
    wantsFocus.current = false
  }, [prefs.chat_open])
  const search = () => {
    if (prefs.chat_open) { focusComposer(); return }
    wantsFocus.current = true
    onPrefChange({ chat_open: true })
  }

  return (
    <div className="app-shell" data-chat={docked ? 'open' : 'closed'}
      data-chatside={prefs.chat_side}>
      <div className="app-body">
        <LeftRail
          boards={boards} groups={groups} activeId={activeId} open={prefs.rail_open} alertsUnread={alertsUnread}
          prefs={prefs} onPrefChange={onPrefChange} onShowBoards={onShowBoards}
          onToggleBoards={() => onPrefChange({ rail_open: !prefs.rail_open })}
          onSelect={onSelectBoard} onNewBoard={onNewBoard} onNewGroup={onNewGroup} onExamplesBoard={onExamplesBoard} onQuestionsBoard={onQuestionsBoard}
          onRenameBoard={onRenameBoard} onDeleteBoard={onDeleteBoard} onMoveBoard={onMoveBoard}
          onRenameGroup={onRenameGroup} onDeleteGroup={onDeleteGroup}
        />
        <main className="main-area">{children(<SearchButton onClick={search} />)}</main>
        {docked && (
          <ChatDock onCollapse={() => onPrefChange({ chat_open: false })} onOpenPage={() => onSelectBoard(CHAT_PAGE_ID)}>
            {chatPanel}
          </ChatDock>
        )}
      </div>
    </div>
  )
}
