import type { ReactNode } from 'react'
import { cx } from '../../lib/cx'

/** A list between rules: a dark one above the first row, a light one under each. Children
 *  are `<li>`s. The role keeps it a list in Safari, which drops unstyled ones. */
export function RuleList({ ordered = false, className, children }: {
  ordered?: boolean
  className?: string
  children: ReactNode
}) {
  const Tag = ordered ? 'ol' : 'ul'
  return <Tag role="list" className={cx('rule-list', className)}>{children}</Tag>
}
