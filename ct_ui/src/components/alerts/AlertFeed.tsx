import { useState } from 'react'
import { useAlerts, useMarkRead } from '../../hooks/useAlerts'
import { Drawer } from '../ui/Drawer'
import { AlertDetail } from './AlertDetail'
import { sevOf } from './severity'
import type { Alert } from '../../types/alert'

/** Alerts shown beside a board before the reader has to open the Alerts page. */
const SHOWN = 6

/** The alerts beside a board, in the order the API gives them. They carry a time label and
 *  no date, so the heading does not claim they are all today's. */
export function AlertFeed({ onViewAll, onAsk }: { onViewAll: () => void; onAsk: (alert: Alert) => void }) {
  const { data: alerts, isError } = useAlerts()
  const markRead = useMarkRead()
  const [openId, setOpenId] = useState<string | null>(null)
  const open = alerts?.find((a) => a.id === openId)
  return (
    <aside className="feed" aria-label="Latest alerts">
      <h2>Latest alerts</h2>
      {isError && !alerts && <p className="feed-note">Alerts are unavailable.</p>}
      {alerts?.length === 0 && <p className="feed-note">No alerts.</p>}
      {alerts?.slice(0, SHOWN).map((a) => {
        const s = sevOf(a.sev)
        return (
          <button key={a.id} type="button" className={'feed-item' + (a.unread ? ' is-unread' : '')}
            onClick={() => { setOpenId(a.id); if (a.unread) markRead.mutate(a.id) }}>
            <span className="feed-meta">
              <span className="pill" style={{ background: s.bg, color: s.fg }}>{s.label}</span>
              {a.time} · {a.meta}
              {a.unread && <span className="feed-new">New</span>}
            </span>
            <span className="feed-title">{a.title}</span>
          </button>
        )
      })}
      {(alerts?.length ?? 0) > 0 && (
        <button type="button" className="btn-outline on-wash" onClick={onViewAll}>
          {alerts!.length > SHOWN ? `View all ${alerts!.length} alerts` : 'View alerts'}
        </button>
      )}
      {open && <Drawer open onClose={() => setOpenId(null)} title="Alert detail"><AlertDetail alert={open} onAsk={onAsk} /></Drawer>}
    </aside>
  )
}
