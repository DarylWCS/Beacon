import type { ReactNode } from 'react'
import { TopNav } from './TopNav'
import { LeftRail } from './LeftRail'
import { ChatDock } from './ChatDock'
import type { Board, BoardGroup, Prefs, PrefsUpdate } from '../../types/board'

const noop = () => {}

export function AppShell({
  boards, groups = [], activeId, prefs, alertsUnread,
  onSelectBoard, onNewBoard, onPrefChange, alertsSlot, chatPanel, children,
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
  alertsSlot?: ReactNode
  chatPanel?: ReactNode
  children: ReactNode
  onNewGroup?: () => void
  onExamplesBoard?: () => void
  onQuestionsBoard?: () => void
  onRenameBoard?: (id: string, name: string) => void
  onDeleteBoard?: (id: string) => void
  onMoveBoard?: (id: string, groupId: string | null) => void
  onRenameGroup?: (id: string, name: string) => void
  onDeleteGroup?: (id: string) => void
}) {
  return (
    <div className="app-shell" data-chat={prefs.chat_open ? 'open' : 'closed'}
      data-chatside={prefs.chat_side} data-dotgrid={String(prefs.dotgrid)}>
      <TopNav
        prefs={prefs} onPrefChange={onPrefChange} chatOpen={prefs.chat_open}
        onToggleRail={() => onPrefChange({ rail_open: !prefs.rail_open })}
        onToggleChat={() => onPrefChange({ chat_open: !prefs.chat_open })}
        onOpenChat={() => onPrefChange({ chat_open: true })}
        alertsSlot={alertsSlot}
      />
      <div className="app-body">
        <LeftRail
          boards={boards} groups={groups} activeId={activeId} open={prefs.rail_open} alertsUnread={alertsUnread}
          onSelect={onSelectBoard} onNewBoard={onNewBoard} onNewGroup={onNewGroup} onExamplesBoard={onExamplesBoard} onQuestionsBoard={onQuestionsBoard}
          onRenameBoard={onRenameBoard} onDeleteBoard={onDeleteBoard} onMoveBoard={onMoveBoard}
          onRenameGroup={onRenameGroup} onDeleteGroup={onDeleteGroup}
        />
        <main className="main-area">{children}</main>
        {prefs.chat_open && (
          <ChatDock side={prefs.chat_side} onCollapse={() => onPrefChange({ chat_open: false })}>
            {chatPanel}
          </ChatDock>
        )}
      </div>
    </div>
  )
}
