import type { ButtonHTMLAttributes } from 'react'
import { cx } from '../../lib/cx'

/** One choice in a row of choices; the chosen one is dark. */
export function Chip({ pressed, className, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { pressed: boolean }) {
  return <button type="button" {...rest} aria-pressed={pressed} className={cx('chip', className)} />
}
