import type { ButtonHTMLAttributes } from 'react'
import { cx } from '../../lib/cx'
import { Icon, type IconName } from './Icon'

export function IconButton({
  name, label, size = 18, className, ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { name: IconName; label: string; size?: number }) {
  return (
    <button type="button" {...rest} className={cx('icon-btn', className)} aria-label={label} title={label}>
      <Icon name={name} size={size} />
    </button>
  )
}
