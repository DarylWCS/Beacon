import { useMemo, useRef, useState, type ReactNode } from 'react'
import { DndContext, PointerSensor, KeyboardSensor, useSensor, useSensors, closestCenter, type DragEndEvent } from '@dnd-kit/core'
import { SortableContext, sortableKeyboardCoordinates, rectSortingStrategy } from '@dnd-kit/sortable'
import { Button } from '../ui/Button'
import { Icon } from '../ui/Icon'
import { PageHead } from '../ui/PageHead'
import { SortableCard } from './SortableCard'
import { AddCardMenu } from './AddCardMenu'
import { ExpandModal } from './ExpandModal'
import { BindMetricDialogContainer } from './BindMetricDialogContainer'
import { ConnectReportDialogContainer } from './ConnectReportDialogContainer'
import { BoardVariablesBar } from './BoardVariablesBar'
import { AskQuestionDialog } from './AskQuestionDialog'
import { InsightPlanDrawer, InsightRunsDrawer } from '../cards/InsightEvidenceDrawer'
import { useInsightRequests } from '../../lib/insight'
import { BoardScopeContext, scopeOf, type BoardScope } from '../../lib/boardScope'
import { useKpiCards } from '../../hooks/useKpiCards'
import { reorderCards } from '../../lib/reorder'
import { useToastStore } from '../../store/toast'
import type { Board as BoardT, BoardVariable, LibraryGroup } from '../../types/board'
import type { Card } from '../../types/card'

/** The library's "Report" item (ct_api/app/atlas/seed.py, blank_report). */
export const REPORT_CARD_KEY = 'blank_report'
/** The library's "AI question" item (blank_insight). */
export const INSIGHT_CARD_KEY = 'blank_insight'

/** "Boards · 6 cards · 1 off target". Its own component, so a new reading does not draw the
 *  whole board again. */
function BoardLabel({ cards, scope }: { cards: Card[]; scope: BoardScope }) {
  const off = useKpiCards(cards, scope).filter((k) => k.data?.rag === 'red' || k.data?.rag === 'amber').length
  return <>Boards · {cards.length} card{cards.length !== 1 && 's'}{off > 0 && ` · ${off} off target`}</>
}

export function Board({
  board, library, justAddedId, onAddCard, onRemoveCard, onDuplicateCard, onRefreshCard, onReorder, onUnbindCard,
  onResizeCard, onUnbindReport, onSetVariables, onOpenChat, onAsk, nav,
}: {
  board: BoardT
  library: LibraryGroup[]
  justAddedId?: string | null
  /** `onAdded` receives the created card, for a card that needs setting up straight away. */
  onAddCard: (key: string, onAdded?: (card: Card) => void) => void
  onRemoveCard: (cardId: string) => void
  onDuplicateCard: (cardId: string) => void
  onRefreshCard: (cardId: string) => void
  onReorder: (items: { id: string; position: number }[]) => void
  onUnbindCard: (cardId: string) => void
  onResizeCard?: (cardId: string, span: Card['span']) => void
  onUnbindReport?: (cardId: string) => void
  /** Saves the board's variables; without it the bar is not shown. */
  onSetVariables?: (variables: BoardVariable[]) => void
  /** Opens a chat that starts from an AI question card's last answer. */
  onOpenChat?: (cardId: string) => void
  /** Opens a new chat about this board. */
  onAsk?: () => void
  /** The names of the boards, on the left of the bar under the heading. */
  nav?: ReactNode
}) {
  const [addOpen, setAddOpen] = useState(false)
  const [expand, setExpand] = useState<Card | null>(null)
  const [connecting, setConnecting] = useState<Card | null>(null)
  const [connectingReport, setConnectingReport] = useState<Card | null>(null)
  const [asking, setAsking] = useState<{ card: Card; isNew: boolean } | null>(null)
  const [showingPlan, setShowingPlan] = useState<Card | null>(null)
  const [showingRuns, setShowingRuns] = useState<Card | null>(null)
  const requestInsight = useInsightRequests((s) => s.request)
  const addAnchor = useRef<HTMLDivElement>(null)
  const push = useToastStore((s) => s.push)
  const cards = board.cards
  const variables = useMemo(() => board.variables ?? [], [board.variables])
  const scope = useMemo(() => scopeOf(variables), [variables])
  const metricIds = useMemo(
    () => [...new Set(cards.map((c) => c.metric_binding?.metric_id).filter((m): m is string => !!m))], [cards])

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  )

  const onDragEnd = (e: DragEndEvent) => {
    const { active, over } = e
    if (!over || active.id === over.id) return
    const next = reorderCards(cards, String(active.id), String(over.id))
    // No optimistic update yet (deferred): the boards query refetches after the
    // PATCH, so the grid may briefly snap back before showing the new order.
    onReorder(next.map((c) => ({ id: c.id, position: c.position })))
  }

  const add = (key: string) => {
    // A report card is empty until it has a report, so ask for one now rather than
    // leaving the user to find "Connect to report…" in the card's menu.
    if (key === REPORT_CARD_KEY) onAddCard(key, (card) => setConnectingReport(card))
    // An AI question is nothing until it has a question: ask for one now.
    else if (key === INSIGHT_CARD_KEY) { onAddCard(key, (card) => setAsking({ card, isNew: true })); return }
    else onAddCard(key)
    push('Card added', 'ok')
  }
  const remove = (id: string) => { onRemoveCard(id); push('Card removed', 'neutral') }
  const duplicate = (id: string) => { onDuplicateCard(id); push('Card duplicated', 'ok') }
  const refresh = (id: string) => { onRefreshCard(id); push('Refreshed just now', 'ok') }

  return (
    <BoardScopeContext.Provider value={scope}>
    <div className="page-main board-page scroll">
      <PageHead label={<BoardLabel cards={cards} scope={scope} />} title={board.name}>
        {onAsk && <Button variant="outline" onClick={onAsk}>Ask about this board</Button>}
        <div ref={addAnchor} style={{ position: 'relative' }}>
          <Button onClick={() => setAddOpen((o) => !o)}>Add card</Button>
          {addOpen && <AddCardMenu library={library} triggerRef={addAnchor} onAdd={add} onClose={() => setAddOpen(false)} />}
        </div>
      </PageHead>
      {(nav || onSetVariables) && (
        <div className="boards-bar">
          {nav}
          {onSetVariables && <BoardVariablesBar variables={variables} onChange={onSetVariables} metricIds={metricIds} />}
        </div>
      )}

      <div>
        {cards.length === 0 ? (
          <div className="board-empty">
            <div style={{ width: 54, height: 54, borderRadius: 'var(--radius)', background: 'var(--surface)', border: '1px solid var(--border)', color: 'var(--text-soft)', display: 'grid', placeItems: 'center' }}>
              <Icon name="grid" size={26} stroke={1.6} />
            </div>
            <div style={{ fontWeight: 700, fontSize: 17, marginTop: 14 }}>This board is empty</div>
            <p style={{ fontSize: 13, color: 'var(--text-soft)', maxWidth: 300, lineHeight: 1.5, margin: '6px 0 16px' }}>
              Add a card from the library, or ask the assistant to build one for you in plain language.
            </p>
            <Button onClick={() => setAddOpen(true)}><Icon name="plus" size={16} />Add your first card</Button>
          </div>
        ) : (
          <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
            <SortableContext items={cards.map((c) => c.id)} strategy={rectSortingStrategy}>
              <div className="board-grid">
                {cards.map((c) => (
                  <SortableCard
                    key={c.id} card={c} aiBadge={c.id === justAddedId}
                    onExpand={() => setExpand(c)}
                    onDuplicate={() => duplicate(c.id)}
                    onRemove={() => remove(c.id)}
                    onRefresh={() => refresh(c.id)}
                    onResize={onResizeCard ? (span) => onResizeCard(c.id, span) : undefined}
                    onConnectReport={() => setConnectingReport(c)}
                    onDisconnectReport={onUnbindReport ? () => { onUnbindReport(c.id); push('Report disconnected', 'neutral') } : undefined}
                    onConnect={() => setConnecting(c)}
                    onDisconnect={() => { onUnbindCard(c.id); push('Metric disconnected', 'neutral') }}
                    onEditQuestion={() => setAsking({ card: c, isNew: false })}
                    onShowPlan={() => setShowingPlan(c)}
                    onRunHistory={() => setShowingRuns(c)}
                    onOpenChat={onOpenChat ? () => onOpenChat(c.id) : undefined}
                  />
                ))}
              </div>
            </SortableContext>
          </DndContext>
        )}
      </div>

      {expand && <ExpandModal card={expand} onClose={() => setExpand(null)} />}
      {connecting && <BindMetricDialogContainer card={connecting} onClose={() => setConnecting(null)} />}
      {connectingReport && <ConnectReportDialogContainer card={connectingReport} onClose={() => setConnectingReport(null)} />}
      {asking && <AskQuestionDialog card={asking.card} isNew={asking.isNew}
        onClose={() => setAsking(null)} onDelete={() => onRemoveCard(asking.card.id)} />}
      {showingPlan && <InsightPlanDrawer plan={showingPlan.insight_binding?.plan}
        error={showingPlan.insight_binding?.plan_status === 'failed' ? showingPlan.insight_binding?.plan_error : null}
        onReplan={() => requestInsight(showingPlan.id, 'plan')} onClose={() => setShowingPlan(null)} />}
      {showingRuns && <InsightRunsDrawer cardId={showingRuns.id} onClose={() => setShowingRuns(null)} />}
    </div>
    </BoardScopeContext.Provider>
  )
}
