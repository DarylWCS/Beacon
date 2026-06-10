import { useRef, useState } from 'react'
import { useAlerts, useMarkAllRead, useMarkRead } from '../../hooks/useAlerts'
import { useToastStore } from '../../store/toast'
import { Icon } from '../ui/Icon'
import { AlertsDropdown } from './AlertsDropdown'
import { AlertDetailDrawer } from './AlertDetailDrawer'

export function AlertsBell({ onViewBoard }: { onViewBoard?: () => void }) {
  const { data: alerts = [] } = useAlerts()
  const markAllRead = useMarkAllRead()
  const markRead = useMarkRead()
  const push = useToastStore((s) => s.push)
  const [open, setOpen] = useState(false)
  const [openId, setOpenId] = useState<string | null>(null)
  const bellRef = useRef<HTMLButtonElement>(null)

  const unread = alerts.filter((a) => a.unread).length
  const active = alerts.find((a) => a.id === openId) ?? null

  const openAlert = (id: string) => {
    setOpenId(id)
    setOpen(false)
    markRead.mutate(id)
  }
  const onAction = (label: string, primary: boolean) => {
    push(label + (primary ? ' — initiated' : ' ✓'), 'ok')
    if (!primary) setOpenId(null)
  }

  return (
    <div style={{ position: 'relative' }}>
      <button
        ref={bellRef} type="button" className={'bell-btn' + (unread ? ' has-unread' : '')}
        onClick={() => setOpen((o) => !o)} aria-label="Alerts" title="Alerts"
      >
        <Icon name="bell" size={18} />
        {unread > 0 && <span className="bell-badge">{unread}</span>}
      </button>
      {open && (
        <AlertsDropdown
          alerts={alerts} unread={unread} triggerRef={bellRef}
          onOpenAlert={openAlert}
          onMarkAllRead={() => { markAllRead.mutate(); setOpen(false) }}
          onViewBoard={onViewBoard}
          onClose={() => setOpen(false)}
        />
      )}
      <AlertDetailDrawer alert={active} onClose={() => setOpenId(null)} onAction={onAction} />
    </div>
  )
}
