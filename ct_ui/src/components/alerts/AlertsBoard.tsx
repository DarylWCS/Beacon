import { useState, type ReactNode } from 'react'
import { useAlerts, useMarkAllRead, useMarkRead } from '../../hooks/useAlerts'
import { useMediaQuery } from '../../hooks/useMediaQuery'
import { Button } from '../ui/Button'
import { Drawer } from '../ui/Drawer'
import { AlertDetail } from './AlertDetail'
import { SEV, sevOf } from './severity'
import type { Alert } from '../../types/alert'

const FILTERS = [
  { key: 'all', label: 'All' },
  ...(['high', 'med', 'low'] as const).map((key) => ({ key, label: SEV[key].label })),
] as const

const Note = ({ title, children }: { title: string; children?: ReactNode }) => (
  <div className="board-empty"><strong className="alerts-note">{title}</strong>{children}</div>
)

export function AlertsBoard({ search, onAsk }: { search?: ReactNode; onAsk: (alert: Alert) => void }) {
  const { data, isError } = useAlerts()
  const markRead = useMarkRead()
  const markAllRead = useMarkAllRead()
  const [filter, setFilter] = useState<(typeof FILTERS)[number]['key']>('all')
  const [openId, setOpenId] = useState<string | null>(null)
  // Below this there is no room for the detail beside the list (alerts.css).
  const narrow = useMediaQuery('(max-width: 1100px)')

  const alerts = data ?? []
  const unread = alerts.filter((a) => a.unread).length
  const shown = alerts.filter((a) => filter === 'all' || (a.sev in SEV ? a.sev : 'low') === filter)
  const picked = shown.find((a) => a.id === openId)
  // Beside the list there is always one to read. Only picking an alert marks it read.
  const open = narrow ? picked : picked ?? shown[0]

  const pick = (a: Alert) => {
    setOpenId(a.id)
    if (a.unread) markRead.mutate(a.id)
  }

  return (
    <div className="board-wrap">
      <div className="board-toolbar">
        <div className="page-head">
          <h1>Alerts</h1>
          {data && <span className="page-meta">{`${alerts.length} alert${alerts.length !== 1 ? 's' : ''} · ${unread} unread`}</span>}
        </div>
        <div className="board-tools">
          {search}
          <Button variant="outline" className="on-wash" onClick={() => markAllRead.mutate()} disabled={unread === 0}>Mark all read</Button>
        </div>
      </div>

      <div className="alerts-page">
        <div className="alerts-main scroll">
          {alerts.length > 0 && (
            <div className="alerts-filters" role="group" aria-label="Show">
              {FILTERS.map((f) => (
                <button key={f.key} type="button" aria-pressed={filter === f.key} onClick={() => setFilter(f.key)}>{f.label}</button>
              ))}
            </div>
          )}
          {!data && (isError
            ? <Note title="Alerts are unavailable">Try again in a moment.</Note>
            : <Note title="Loading…" />)}
          {data && alerts.length === 0 && <Note title="No alerts">Alerts from your operation will appear here.</Note>}
          {alerts.length > 0 && shown.length === 0 && (
            <p className="feed-note">No {FILTERS.find((f) => f.key === filter)?.label.toLowerCase()} alerts.</p>
          )}
          {shown.map((a) => {
            const s = sevOf(a.sev)
            return (
              <button key={a.id} type="button" className={'alert-row' + (a.unread ? ' is-unread' : '')}
                aria-current={a.id === open?.id ? 'true' : undefined} onClick={() => pick(a)}>
                <span className="pill" style={{ background: s.bg, color: s.fg }}>{s.label}</span>
                <span className="alert-row-text">
                  <span className="alert-row-title">{a.title}</span>
                  <span className="alert-row-meta">{a.time} · {a.meta}</span>
                </span>
                {a.unread && <span className="feed-new">New</span>}
              </button>
            )
          })}
        </div>
        {!narrow && open && (
          <aside className="alerts-side scroll" aria-label="Alert detail"><AlertDetail key={open.id} alert={open} onAsk={onAsk} /></aside>
        )}
      </div>
      {narrow && open && (
        <Drawer open onClose={() => setOpenId(null)} title="Alert detail"><AlertDetail alert={open} onAsk={onAsk} /></Drawer>
      )}
    </div>
  )
}
