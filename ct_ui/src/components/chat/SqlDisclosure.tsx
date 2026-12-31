import { useState } from 'react'
import { Icon } from '../ui/Icon'
import type { ChatSql } from '../../types/chat'

/**
 * The query behind an answer, collapsed by default.
 *
 * The point is accountability rather than convenience: a number from a generated query
 * is only trustworthy if the query can be read. Collapsed because most of the time the
 * answer is enough, one click away because sometimes it is not.
 */
export function SqlDisclosure({ items }: { items: ChatSql[] }) {
  const [open, setOpen] = useState(false)
  if (!items.length) return null

  const summary = items.length === 1 ? describe(items[0]) : ''

  return (
    <div className="sql-disclosure">
      <button
        type="button"
        className="sql-toggle"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <Icon name={open ? 'chevronDown' : 'chevronRight'} size={12} />
        <span>{open ? 'Hide' : 'Show'} {items.length === 1 ? 'the query' : `the ${items.length} queries`}</span>
        <span className="sql-summary mono">{summary}</span>
      </button>
      {open && <SqlBodies items={items} />}
    </div>
  )
}

/** The queries themselves, each with a Copy button. */
export function SqlBodies({ items }: { items: ChatSql[] }) {
  return (
    <div className="sql-bodies">
      {items.map((item, i) => (
        <div key={i} className="sql-body">
          <div className="sql-body-head">
            <span className="mono">{describe(item)}</span>
            <button
              type="button"
              className="sql-copy"
              onClick={() => { void navigator.clipboard?.writeText(item.sql) }}
            >
              Copy
            </button>
          </div>
          <pre className="mono">{item.sql}</pre>
        </div>
      ))}
    </div>
  )
}

function describe(item: ChatSql): string {
  const bits: string[] = []
  if (item.rows != null) bits.push(`${item.rows} row${item.rows === 1 ? '' : 's'}`)
  if (item.ms != null) bits.push(`${item.ms} ms`)
  return bits.join(' · ')
}
