import { Icon, type IconName } from '../ui/Icon'
import { sevOf } from './severity'
import type { Alert } from '../../types/alert'

export function AlertRow({ alert, onOpen }: { alert: Alert; onOpen: () => void }) {
  const s = sevOf(alert.sev)
  return (
    <button type="button" className="alert-row" onClick={onOpen}>
      <span style={{ position: 'relative', flex: 'none' }}>
        <span style={{ width: 32, height: 32, borderRadius: 9, background: s.bg, color: s.fg, display: 'grid', placeItems: 'center' }}>
          <Icon name={alert.icon as IconName} size={16} />
        </span>
        {alert.unread && (
          <span style={{ position: 'absolute', top: -2, right: -2, width: 8, height: 8, borderRadius: 999, background: 'var(--accent)', border: '2px solid var(--surface)' }} />
        )}
      </span>
      <div style={{ minWidth: 0, flex: 1 }}>
        <div style={{ fontSize: 13, fontWeight: alert.unread ? 600 : 500, lineHeight: 1.35, textWrap: 'pretty' }}>{alert.title}</div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 7, marginTop: 3, fontSize: 11, color: 'var(--text-faint)' }}>
          <span style={{ width: 5, height: 5, borderRadius: 999, background: s.dot }} />
          <span>{alert.meta}</span><span>·</span><span className="mono">{alert.time}</span>
        </div>
      </div>
      <Icon name="chevronRight" size={15} style={{ color: 'var(--text-faint)', flex: 'none', alignSelf: 'center' }} />
    </button>
  )
}
