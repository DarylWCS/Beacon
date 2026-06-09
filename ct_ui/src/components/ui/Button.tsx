import type { ButtonHTMLAttributes } from 'react'
import { cx } from '../../lib/cx'

type Variant = 'primary' | 'outline' | 'ghost'

export function Button({
  variant = 'primary', size = 'md', className, ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: 'sm' | 'md' }) {
  return <button className={cx(`btn-${variant}`, size === 'sm' && 'sm', className)} {...rest} />
}
