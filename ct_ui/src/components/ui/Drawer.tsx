import { useRef, type ReactNode } from 'react'
import { cx } from '../../lib/cx'
import { useDialog } from './useDialog'
import { IconButton } from './IconButton'

export function Drawer({ open, onClose, title, className, children, footer }: {
  open: boolean
  onClose: () => void
  title?: string
  className?: string
  children: ReactNode
  footer?: ReactNode
}) {
  const ref = useRef<HTMLDivElement>(null)
  useDialog(ref, { open, onClose })
  if (!open) return null
  return (
    <>
      <div className="drawer-scrim" style={{ animation: 'fade-in .16s ease' }} onClick={onClose} />
      <aside
        ref={ref} className={cx('drawer', className)} role="dialog" aria-modal="true" aria-label={title}
        tabIndex={-1} style={{ animation: 'slide-in-right .26s cubic-bezier(.2,.8,.2,1)' }}
      >
        <div className="drawer-head">
          <div style={{ fontSize: 12, fontWeight: 500, color: 'var(--text-faint)' }}>{title}</div>
          <IconButton name="x" label="Close" onClick={onClose} />
        </div>
        <div className="drawer-body scroll">{children}</div>
        {footer && <div className="drawer-foot">{footer}</div>}
      </aside>
    </>
  )
}
