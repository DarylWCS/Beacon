import { useRef, type ReactNode, type MouseEvent } from 'react'
import { useDialog } from './useDialog'
import { IconButton } from './IconButton'

export function Modal({ open, onClose, title, subtitle, children }: {
  open: boolean
  onClose: () => void
  title?: string
  subtitle?: string
  children: ReactNode
}) {
  const ref = useRef<HTMLDivElement>(null)
  useDialog(ref, { open, onClose })
  if (!open) return null
  const onScrim = (e: MouseEvent) => { if (e.target === e.currentTarget) onClose() }
  return (
    <div className="modal-scrim" style={{ animation: 'fade-in .16s ease' }} onClick={onScrim}>
      <div
        ref={ref} className="modal-card" role="dialog" aria-modal="true" aria-label={title}
        tabIndex={-1} style={{ animation: 'pop-in .18s ease' }}
      >
        <div className="modal-head">
          <div style={{ minWidth: 0 }}>
            <div style={{ fontSize: 17, fontWeight: 700, letterSpacing: '-0.015em' }}>{title}</div>
            {subtitle && <div style={{ fontSize: 12, color: 'var(--text-soft)' }}>{subtitle}</div>}
          </div>
          <IconButton name="x" label="Close" onClick={onClose} />
        </div>
        <div className="modal-body scroll">{children}</div>
      </div>
    </div>
  )
}
