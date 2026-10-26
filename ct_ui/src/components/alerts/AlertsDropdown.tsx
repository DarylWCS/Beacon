import type { RefObject } from 'react'
import { Popover } from '../ui/Popover'
import { Icon } from '../ui/Icon'
import { AlertRow } from './AlertRow'
import type { Alert } from '../../types/alert'

export function AlertsDropdown({ alerts, unread, onOpenAlert, onMarkAllRead, onViewBoard, onClose, triggerRef }: {
  alerts: Alert[]
  unread: number
  onOpenAlert: (id: string) => void
  onMarkAllRead: () => void
  onViewBoard?: () => void
  onClose: () => void
  triggerRef?: RefObject<HTMLElement | null>
}) {
  return (
    <Popover onClose={onClose} triggerRef={triggerRef} role="dialog" className="alerts-pop">
      <div className="alerts-pop-head">
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <span style={{ fontSize: 13, fontWeight: 700 }}>Alerts</span>
          {unread > 0 && (
            <span style={{ fontSize: 11, fontWeight: 600, color: 'var(--text-soft)', background: 'var(--gray-100)', padding: '1px 7px', borderRadius: 'var(--radius-sm)' }}>{unread} new</span>
          )}
        </div>
        <button type="button" className="btn-ghost sm" onClick={onMarkAllRead}>Mark all read</button>
      </div>
      <div className="alerts-list scroll">
        {alerts.map((a) => <AlertRow key={a.id} alert={a} onOpen={() => onOpenAlert(a.id)} />)}
      </div>
      <button type="button" className="alerts-pop-foot" onClick={() => { onViewBoard?.(); onClose() }}>View Alerts Board<Icon name="arrowRight" size={14} /></button>
    </Popover>
  )
}
