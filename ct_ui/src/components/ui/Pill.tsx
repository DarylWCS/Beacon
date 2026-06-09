import type { ReactNode } from 'react'
import { cx } from '../../lib/cx'

export type PillTone = 'pos' | 'neg' | 'warn' | 'neutral' | 'accent'

export function Pill({ tone = 'neutral', className, children }: {
  tone?: PillTone
  className?: string
  children: ReactNode
}) {
  return <span className={cx('pill', `pill-${tone}`, className)}>{children}</span>
}
