import { Drawer } from '../ui/Drawer'
import { Icon, type IconName } from '../ui/Icon'
import { Sparkline } from '../charts/Sparkline'
import { sevOf, sevColor } from './severity'
import type { Alert } from '../../types/alert'

export function AlertDetailDrawer({ alert, onClose, onAction }: {
  alert: Alert | null
  onClose: () => void
  onAction: (label: string, primary: boolean) => void
}) {
  if (!alert) return null
  const s = sevOf(alert.sev)
  const footer = (
    <>
      <div className="eyebrow" style={{ fontSize: 11, color: 'var(--text-faint)', marginBottom: 9 }}>Recommended actions</div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 7 }}>
        {alert.detail.actions.map((act, i) => (
          <button
            key={act} type="button" className={i === 0 ? 'btn-primary' : 'btn-outline'}
            style={{ width: '100%', justifyContent: 'space-between' }}
            onClick={() => onAction(act, i === 0)}
          >
            {act}<Icon name={i === 0 ? 'arrowRight' : 'check'} size={15} stroke={2} />
          </button>
        ))}
      </div>
    </>
  )
  return (
    <Drawer open onClose={onClose} title="Alert detail" footer={footer}>
      <div style={{ display: 'flex', gap: 12, alignItems: 'flex-start' }}>
        <span style={{ width: 40, height: 40, borderRadius: 11, background: s.bg, color: s.fg, display: 'grid', placeItems: 'center', flex: 'none' }}>
          <Icon name={alert.icon as IconName} size={20} />
        </span>
        <div>
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, background: s.bg, color: s.fg, padding: '2px 8px', borderRadius: 999, fontSize: 11, fontWeight: 700 }}>
            <span style={{ width: 6, height: 6, borderRadius: 999, background: s.dot }} />{s.label} severity
          </span>
          <h2 style={{ margin: '8px 0 0', fontSize: 17, fontWeight: 700, letterSpacing: '-0.01em', lineHeight: 1.3, textWrap: 'balance' }}>{alert.title}</h2>
          <div style={{ fontSize: 12, color: 'var(--text-faint)', marginTop: 5 }}>{alert.meta} · {alert.time}</div>
        </div>
      </div>

      <p style={{ fontSize: 13.5, lineHeight: 1.6, color: 'var(--text-soft)', marginTop: 16, textWrap: 'pretty' }}>{alert.detail.summary}</p>

      <div className="stat-grid">
        {alert.detail.stats.map(([k, v]) => (
          <div key={k} className="stat-cell">
            <div className="eyebrow" style={{ fontSize: 11, color: 'var(--text-faint)' }}>{k}</div>
            <div className="tnum" style={{ fontSize: 19, fontWeight: 700, marginTop: 3 }}>{v}</div>
          </div>
        ))}
      </div>

      <div style={{ marginTop: 18 }}>
        <div className="eyebrow" style={{ fontSize: 11, color: 'var(--text-faint)', marginBottom: 8 }}>{alert.detail.seriesLabel}</div>
        <div style={{ border: '1px solid var(--border)', borderRadius: 'var(--radius)', padding: 14, background: 'var(--surface-2)' }}>
          <Sparkline values={alert.detail.series} w={360} h={70} color={sevColor(alert.sev)} />
        </div>
      </div>
    </Drawer>
  )
}
