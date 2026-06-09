import { useToastStore, type ToastKind } from '../../store/toast'
import { Icon } from './Icon'

const DOT: Record<ToastKind, string> = {
  ok: 'var(--pos)', warn: 'var(--warn)', neutral: 'var(--text-faint)',
}

export function ToastHost() {
  const toasts = useToastStore((s) => s.toasts)
  return (
    <div className="toast-stack" aria-live="polite">
      {toasts.map((t) => (
        <div key={t.id} className="toast" style={{ animation: 'pop-in .16s ease' }}>
          <span style={{
            width: 16, height: 16, borderRadius: 999, flex: 'none',
            background: DOT[t.kind], display: 'grid', placeItems: 'center',
          }}>
            <Icon name={t.kind === 'warn' ? 'alert' : 'check'} size={10} stroke={3} style={{ color: '#fff' }} />
          </span>
          <span>{t.msg}</span>
        </div>
      ))}
    </div>
  )
}
