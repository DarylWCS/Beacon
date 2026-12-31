import type { ReactNode } from 'react'

/** The top of every page: a small coloured line, the page's one h1, and its buttons on
 *  the right (`children`). */
export function PageHead({ label, title, size = 40, children }: {
  label: ReactNode
  title: ReactNode
  /** Heading size in px: 46 on Briefing, 32 on Chat. */
  size?: 46 | 40 | 32
  children?: ReactNode
}) {
  return (
    <header className="page-heading">
      <div className="page-heading-text">
        <p className="label-line">{label}</p>
        <h1 style={{ fontSize: size }}>{title}</h1>
      </div>
      {children && <div className="page-heading-tools">{children}</div>}
    </header>
  )
}
