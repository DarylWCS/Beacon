import { useState } from 'react'
import { useAlerts, useMarkAllRead, useMarkRead } from '../../hooks/useAlerts'
import { useToastStore } from '../../store/toast'
import { Icon, type IconName } from '../ui/Icon'
import { Button } from '../ui/Button'
import { AlertDetailDrawer } from './AlertDetailDrawer'
import { sevOf } from './severity'
import type { Alert } from '../../types/alert'

function AlertCard({ alert, onOpen }: { alert: Alert; onOpen: () => void }) {
  const s = sevOf(alert.sev)
  return (
    <button type="button" className="alert-card" onClick={onOpen}>
      <div className="alert-card-head">
        <span className="alert-card-chip" style={{ background: s.bg, color: s.fg }}>
          <Icon name={alert.icon as IconName} size={18} />
        </span>
        <span className="alert-sev-pill" style={{ background: s.bg, color: s.fg }}>
          <span style={{ width: 6, height: 6, borderRadius: 999, background: s.dot }} />{s.label}
        </span>
        {alert.unread && <span className="alert-card-dot" />}
      </div>
      <div className="alert-card-title">{alert.title}</div>
      <div className="alert-card-summary">{alert.detail.summary}</div>
      <div className="alert-card-meta">
        <span style={{ width: 5, height: 5, borderRadius: 999, background: s.dot, flex: 'none' }} />
        <span style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{alert.meta}</span>
        <span>·</span><span className="mono">{alert.time}</span>
      </div>
    </button>
  )
}

export function AlertsBoard() {
  const { data: alerts = [] } = useAlerts()
  const markAllRead = useMarkAllRead()
  const markRead = useMarkRead()
  const push = useToastStore((s) => s.push)
  const [openId, setOpenId] = useState<string | null>(null)

  const unread = alerts.filter((a) => a.unread).length
  const active = alerts.find((a) => a.id === openId) ?? null

  const openAlert = (id: string) => { setOpenId(id); markRead.mutate(id) }
  const onAction = (label: string, primary: boolean) => {
    push(label + (primary ? ' — initiated' : ' ✓'), 'ok')
    if (!primary) setOpenId(null)
  }

  return (
    <div className="board-wrap">
      <div className="board-toolbar">
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0 }}>
          <span style={{ width: 30, height: 30, borderRadius: 9, background: 'var(--accent-soft)', color: 'var(--accent)', display: 'grid', placeItems: 'center', flex: 'none' }}>
            <Icon name="bell" size={16} />
          </span>
          <div style={{ minWidth: 0 }}>
            <h1 style={{ margin: 0, fontSize: 17, fontWeight: 700, letterSpacing: '-0.015em' }}>Alerts</h1>
            <div style={{ fontSize: 11.5, color: 'var(--text-faint)' }}>{`${alerts.length} alert${alerts.length !== 1 ? 's' : ''} · ${unread} unread`}</div>
          </div>
        </div>
        <Button variant="outline" size="sm" onClick={() => markAllRead.mutate()} disabled={unread === 0}>Mark all read</Button>
      </div>

      <div className="board-scroll scroll">
        {alerts.length === 0 ? (
          <div className="board-empty">
            <div style={{ width: 54, height: 54, borderRadius: 15, background: 'var(--accent-softer)', color: 'var(--accent)', display: 'grid', placeItems: 'center' }}>
              <Icon name="bell" size={26} stroke={1.6} />
            </div>
            <div style={{ fontWeight: 700, fontSize: 15, marginTop: 14 }}>No alerts</div>
            <p style={{ fontSize: 13, color: 'var(--text-soft)', maxWidth: 300, lineHeight: 1.5, margin: '6px 0 0' }}>
              You're all caught up. Operational alerts will appear here for review.
            </p>
          </div>
        ) : (
          <div className="alerts-board-grid">
            {alerts.map((a) => <AlertCard key={a.id} alert={a} onOpen={() => openAlert(a.id)} />)}
          </div>
        )}
      </div>

      <AlertDetailDrawer alert={active} onClose={() => setOpenId(null)} onAction={onAction} />
    </div>
  )
}
