import type { ReactNode } from 'react'
import { cx } from '../../lib/cx'
import type { Rag } from '../../types/card'

export type PillTone = 'pos' | 'neg' | 'warn' | 'neutral' | 'accent'

/** A threshold status as a pill tone. */
// eslint-disable-next-line react-refresh/only-export-components
export const RAG_TONE: Record<Rag, PillTone> = { red: 'neg', amber: 'warn', green: 'pos' }

export function Pill({ tone = 'neutral', className, children }: {
  tone?: PillTone
  className?: string
  children: ReactNode
}) {
  return <span className={cx('pill', `pill-${tone}`, className)}>{children}</span>
}

/** The status itself, as a word: for a value whose number does not carry the colour. */
export function RagPill({ rag }: { rag: Rag }) {
  return <Pill tone={RAG_TONE[rag]} className="pill-rag">{rag[0].toUpperCase() + rag.slice(1)}</Pill>
}
