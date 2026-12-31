import { cx } from '../../lib/cx'

/** A finding as a sentence, its key figures in `**bold**`. `tone` gives the bold text a
 *  status colour. Text only: nothing else in it is read as markup. */
export function Statement({ text, tone, as: Tag = 'p', className }: {
  text: string
  tone?: 'neg' | 'warn' | 'pos'
  /** `span` inside a button, a heading where the statement names a section. */
  as?: 'p' | 'span' | 'h2' | 'h3'
  className?: string
}) {
  // split keeps the captured text, so every odd part is a bold one
  const parts = text.split(/\*\*(.+?)\*\*/)
  return (
    <Tag className={cx('statement', className)}>
      {parts.map((part, i) => (i % 2
        ? <strong key={i} style={tone && { color: `var(--${tone})` }}>{part}</strong>
        : part))}
    </Tag>
  )
}
