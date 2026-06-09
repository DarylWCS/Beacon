import { useRef, type ReactNode } from 'react'
import { useDialog } from './useDialog'
import { IconButton } from './IconButton'

export function Drawer({ open, onClose, title, children, footer }: {
  open: boolean
  onClose: () => void
  title?: string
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
        ref={ref} className="drawer" role="dialog" aria-modal="true" aria-label={title}
        tabIndex={-1} style={{ animation: 'slide-in-right .26s cubic-bezier(.2,.8,.2,1)' }}
      >
        <div className="drawer-head">
          <div className="eyebrow" style={{ fontSize: 10.5, color: 'var(--text-faint)' }}>{title}</div>
        </div>
        <div className="drawer-body scroll">{children}</div>
        {footer && <div className="drawer-foot">{footer}</div>}
      </aside>
      {/* Close button sits outside ref so it does not enter the focus-trap cycle */}
      <IconButton name="x" label="Close" onClick={onClose} className="drawer-close" />
    </>
  )
}
