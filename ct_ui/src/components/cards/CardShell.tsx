import { useCallback, useRef, useState, type HTMLAttributes } from 'react'
import { Icon, type IconName } from '../ui/Icon'
import { IconButton } from '../ui/IconButton'
import { Popover } from '../ui/Popover'
import { CardBody } from './CardBody'
import { useToastStore } from '../../store/toast'
import { useInsightRequests } from '../../lib/insight'
import type { Card } from '../../types/card'

const WIDTHS: Card['span'][] = [1, 2, 3, 4]

const TYPE_ICON: Record<Card['type'], IconName> = {
  kpi: 'kpi', line: 'line', bar: 'bar', donut: 'donut', table: 'table', form: 'form',
  bullet: 'feed', heatmap: 'grid', stacked_bar: 'layers', waterfall: 'bar', insight: 'sparkles',
}

export function CardShell({
  card, aiBadge = false, isDragging = false, isDragOver = false, dragHandleProps,
  onExpand, onDuplicate, onRemove, onRefresh, onConnect, onDisconnect, onResize,
  onConnectReport, onDisconnectReport, onEditQuestion, onShowPlan, onRunHistory, onOpenChat,
}: {
  card: Card
  aiBadge?: boolean
  isDragging?: boolean
  isDragOver?: boolean
  dragHandleProps?: HTMLAttributes<HTMLButtonElement>
  onExpand: () => void
  onDuplicate: () => void
  onRemove: () => void
  onRefresh?: () => void
  onConnect: () => void
  onDisconnect: () => void
  onResize?: (span: Card['span']) => void
  onConnectReport?: () => void
  onDisconnectReport?: () => void
  /** AI question cards: the question dialog and the saved plan. */
  onEditQuestion?: () => void
  onShowPlan?: () => void
  onRunHistory?: () => void
  onOpenChat?: () => void
}) {
  const [menu, setMenu] = useState(false)
  const menuAnchor = useRef<HTMLDivElement>(null)
  const push = useToastStore((s) => s.push)
  // stable so Popover's effect doesn't re-subscribe on every render of a big board
  const closeMenu = useCallback(() => setMenu(false), [])

  const requestInsight = useInsightRequests((s) => s.request)
  const isInsight = card.type === 'insight'
  // An AI question card refreshes by running its plan, which the live card does.
  const refresh = () => {
    if (isInsight) requestInsight(card.id, 'run')
    else if (onRefresh) onRefresh()
    else push('Refreshed just now', 'ok')
  }

  return (
    <div className="opcard" data-span={card.span} style={{
      gridColumn: `span ${card.span}`,
      opacity: isDragging ? 0.35 : 1,
      animation: card._new ? 'card-land .45s cubic-bezier(.2,.8,.2,1)' : 'none',
    }}>
      <div className={'opcard-inner' + (isDragging ? ' is-dragging' : '')} style={{
        outline: isDragOver ? '2px solid var(--accent)' : 'none',
        outlineOffset: 2,
        borderColor: aiBadge ? 'var(--accent-ring)' : 'var(--border)',
      }}>
        <div className="opcard-head">
          <button type="button" className="drag-handle" aria-label="Drag to reorder" title="Drag to reorder" {...dragHandleProps}>
            <Icon name="drag" size={15} />
          </button>
          <div className="card-type-chip"><Icon name={TYPE_ICON[card.type]} size={14} stroke={1.9} /></div>
          <div style={{ minWidth: 0, flex: 1 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
              <h3 style={{ margin: 0, fontSize: 13, fontWeight: 600, color: 'var(--gray-700)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{card.title}</h3>
              {aiBadge && <span className="ai-chip"><Icon name="sparkles" size={10} stroke={2} />AI</span>}
            </div>
            {card.subtitle && <div style={{ fontSize: 11.5, color: 'var(--text-faint)', marginTop: 1, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{card.subtitle}</div>}
          </div>
          <div ref={menuAnchor} style={{ position: 'relative', flex: 'none' }}>
            <IconButton name="more" label="Card options" size={14} className="opcard-menu" aria-expanded={menu} onClick={() => setMenu((m) => !m)} />
            {menu && (
              <Popover onClose={closeMenu} triggerRef={menuAnchor} className="menu-pop">
                <button type="button" onClick={() => { setMenu(false); onExpand() }}><Icon name="expand" size={15} />Open fullscreen</button>
                <button type="button" onClick={() => { setMenu(false); onDuplicate() }}><Icon name="duplicate" size={15} />Duplicate</button>
                <button type="button" onClick={() => { setMenu(false); refresh() }}><Icon name="refresh" size={15} />Refresh data</button>
                {isInsight ? (
                  <>
                    {onEditQuestion && <button type="button" onClick={() => { setMenu(false); onEditQuestion() }}><Icon name="sparkles" size={15} />Edit question…</button>}
                    <button type="button" onClick={() => { setMenu(false); requestInsight(card.id, 'plan') }}><Icon name="refresh" size={15} />Re-plan</button>
                    {onShowPlan && <button type="button" onClick={() => { setMenu(false); onShowPlan() }}><Icon name="notes" size={15} />Show plan</button>}
                    {onRunHistory && <button type="button" onClick={() => { setMenu(false); onRunHistory() }}><Icon name="clock" size={15} />Run history</button>}
                    {onOpenChat && <button type="button" onClick={() => { setMenu(false); onOpenChat() }}><Icon name="send" size={15} />Open in chat</button>}
                  </>
                ) : card.report_binding ? (
                  <>
                    {onConnectReport && <button type="button" onClick={() => { setMenu(false); onConnectReport() }}><Icon name="table" size={15} />Change report…</button>}
                    {onDisconnectReport && <button type="button" onClick={() => { setMenu(false); onDisconnectReport() }}><Icon name="x" size={15} />Disconnect report</button>}
                  </>
                ) : card.metric_binding ? (
                  <>
                    <button type="button" onClick={() => { setMenu(false); onConnect() }}><Icon name="kpi" size={15} />Edit metric…</button>
                    <button type="button" onClick={() => { setMenu(false); onDisconnect() }}><Icon name="x" size={15} />Disconnect</button>
                  </>
                ) : (
                  <>
                    <button type="button" onClick={() => { setMenu(false); onConnect() }}><Icon name="kpi" size={15} />Connect to metric…</button>
                    {onConnectReport && <button type="button" onClick={() => { setMenu(false); onConnectReport() }}><Icon name="table" size={15} />Connect to report…</button>}
                  </>
                )}
                {onResize && (
                  <div className="menu-width" role="group" aria-label="Card width">
                    <Icon name="expand" size={15} />
                    <span>Width</span>
                    {WIDTHS.map((w) => (
                      <button key={w} type="button" aria-label={`Width ${w} of 4`} aria-pressed={card.span === w}
                        className={card.span === w ? 'is-on' : ''}
                        onClick={() => { setMenu(false); if (w !== card.span) onResize(w) }}>{w}</button>
                    ))}
                  </div>
                )}
                <div style={{ height: 1, background: 'var(--border)', margin: '4px 0' }} />
                <button type="button" className="danger" onClick={() => { setMenu(false); onRemove() }}><Icon name="trash" size={15} />Remove</button>
              </Popover>
            )}
          </div>
        </div>
        <div className="opcard-body"><CardBody card={card} /></div>
      </div>
    </div>
  )
}
