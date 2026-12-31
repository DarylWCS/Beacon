import type { ButtonHTMLAttributes } from 'react'
import { cx } from '../../lib/cx'

type Variant = 'primary' | 'outline' | 'dark' | 'text' | 'ghost'

export function Button({
  variant = 'primary', size = 'md', className, ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: 'sm' | 'md' | 'lg' }) {
  // type="button" before {...rest} so it defaults to a non-submitting button
  // but callers can still pass type="submit" explicitly.
  return <button type="button" {...rest} className={cx(`btn-${variant}`, size !== 'md' && size, className)} />
}
