import type { ReactNode } from 'react'
import { useMediaQuery } from '../../hooks/useMediaQuery'
import { cx } from '../../lib/cx'
import { Drawer } from './Drawer'

/** The tinted column on the right of a page. Below 1100px there is no room beside the
 *  page: with `onClose` it becomes a drawer, shown while `open`; without, it stays in the
 *  page and the page's own CSS puts it under the main column. */
export function SidePanel({ label, open = false, onClose, className, children }: {
  /** Names the panel for screen readers, and titles the drawer. */
  label: string
  /** Only read as a drawer: beside the page the panel always shows. */
  open?: boolean
  onClose?: () => void
  className?: string
  children: ReactNode
}) {
  const narrow = useMediaQuery('(max-width: 1100px)')
  if (narrow && onClose) {
    return <Drawer open={open} onClose={onClose} title={label} className="drawer-wash">{children}</Drawer>
  }
  return <aside className={cx('side-panel scroll', className)} aria-label={label}>{children}</aside>
}
