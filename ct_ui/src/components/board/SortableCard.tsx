import { useSortable } from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import type { HTMLAttributes } from 'react'
import { CardShell } from '../cards/CardShell'
import type { Card } from '../../types/card'

export function SortableCard({
  card, headline, aiBadge, onExpand, onDuplicate, onRemove, onRefresh, onConnect, onDisconnect, onResize,
  onConnectReport, onDisconnectReport, onEditQuestion, onShowPlan, onRunHistory, onOpenChat,
}: {
  card: Card
  headline?: boolean
  aiBadge?: boolean
  onExpand: () => void
  onDuplicate: () => void
  onRemove: () => void
  onRefresh?: () => void
  onConnect: () => void
  onDisconnect: () => void
  onResize?: (span: Card['span']) => void
  onConnectReport?: () => void
  onDisconnectReport?: () => void
  onEditQuestion?: () => void
  onShowPlan?: () => void
  onRunHistory?: () => void
  onOpenChat?: () => void
}) {
  const { setNodeRef, listeners, transform, transition, isDragging, isOver } = useSortable({ id: card.id })
  // dnd-kit `listeners` are pointer/keyboard handlers; we deliberately do NOT spread
  // `attributes` (its role="button"/tabIndex clash with our native <button> handle).
  return (
    <div ref={setNodeRef} style={{ transform: CSS.Transform.toString(transform), transition, gridColumn: `span ${card.span}` }}>
      <CardShell
        card={card} headline={headline} aiBadge={aiBadge} isDragging={isDragging} isDragOver={isOver}
        dragHandleProps={listeners as HTMLAttributes<HTMLButtonElement>}
        onExpand={onExpand} onDuplicate={onDuplicate} onRemove={onRemove} onRefresh={onRefresh}
        onConnect={onConnect} onDisconnect={onDisconnect} onResize={onResize}
        onConnectReport={onConnectReport} onDisconnectReport={onDisconnectReport}
        onEditQuestion={onEditQuestion} onShowPlan={onShowPlan} onRunHistory={onRunHistory}
        onOpenChat={onOpenChat}
      />
    </div>
  )
}
