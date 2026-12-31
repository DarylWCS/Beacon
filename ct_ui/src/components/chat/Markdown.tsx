import type { ReactNode } from 'react'

/**
 * A small markdown renderer for assistant replies.
 *
 * Deliberately not a library: the assistant writes short operational prose, and the
 * subset below covers it at a fraction of the bundle cost.
 *
 * The output is untrusted model text, so nothing here can produce HTML. React escapes
 * everything by construction, and links are rendered as visible text rather than
 * anchors so a fabricated URL cannot be clicked by mistake.
 */

function inline(text: string, keyPrefix: string): ReactNode[] {
  const out: ReactNode[] = []
  // Order matters: code first, so ** inside a code span is not treated as bold.
  const pattern = /(`[^`]+`)|(\*\*[^*]+\*\*)|(\*[^*]+\*)|(\[[^\]]+\]\([^)]+\))|(https?:\/\/\S+)/g
  let last = 0
  let m: RegExpExecArray | null
  let i = 0

  while ((m = pattern.exec(text)) !== null) {
    if (m.index > last) out.push(<span key={`${keyPrefix}-t${i}`}>{text.slice(last, m.index)}</span>)
    const token = m[0]
    if (token.startsWith('`')) {
      out.push(<code key={`${keyPrefix}-c${i}`} className="mono md-code">{token.slice(1, -1)}</code>)
    } else if (token.startsWith('**')) {
      out.push(<strong key={`${keyPrefix}-b${i}`}>{token.slice(2, -2)}</strong>)
    } else if (token.startsWith('[')) {
      // Show the label and the destination as text; never a live anchor.
      const label = token.slice(1, token.indexOf(']'))
      out.push(<span key={`${keyPrefix}-l${i}`}>{label}</span>)
    } else if (token.startsWith('http')) {
      out.push(<span key={`${keyPrefix}-u${i}`} className="mono">{token}</span>)
    } else {
      out.push(<em key={`${keyPrefix}-i${i}`}>{token.slice(1, -1)}</em>)
    }
    last = m.index + token.length
    i += 1
  }
  if (last < text.length) out.push(<span key={`${keyPrefix}-t${i}`}>{text.slice(last)}</span>)
  return out
}

export function Markdown({ text, lead = false }: {
  text: string
  /** Draw a first paragraph as a statement: the answer, before its explanation. */
  lead?: boolean
}) {
  if (!text) return null
  const lines = text.split('\n')
  const blocks: ReactNode[] = []
  let i = 0
  let key = 0

  while (i < lines.length) {
    const line = lines[i]

    // fenced code
    if (line.trimStart().startsWith('```')) {
      const body: string[] = []
      i += 1
      while (i < lines.length && !lines[i].trimStart().startsWith('```')) {
        body.push(lines[i])
        i += 1
      }
      i += 1
      blocks.push(
        <pre key={`k${key++}`} className="md-pre mono">{body.join('\n')}</pre>,
      )
      continue
    }

    // bullet list
    if (/^\s*[-*]\s+/.test(line)) {
      const items: string[] = []
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*[-*]\s+/, ''))
        i += 1
      }
      blocks.push(
        <ul key={`k${key++}`} className="md-list">
          {items.map((it, n) => <li key={n}>{inline(it, `k${key}-${n}`)}</li>)}
        </ul>,
      )
      continue
    }

    // numbered list
    if (/^\s*\d+\.\s+/.test(line)) {
      const items: string[] = []
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*\d+\.\s+/, ''))
        i += 1
      }
      blocks.push(
        <ol key={`k${key++}`} className="md-list">
          {items.map((it, n) => <li key={n}>{inline(it, `k${key}-${n}`)}</li>)}
        </ol>,
      )
      continue
    }

    // table: a header row followed by a --- separator
    if (line.includes('|') && i + 1 < lines.length && /^[\s|:-]+$/.test(lines[i + 1])) {
      const cells = (row: string) =>
        row.split('|').map((c) => c.trim()).filter((c, n, a) => !(c === '' && (n === 0 || n === a.length - 1)))
      const head = cells(line)
      i += 2
      const rows: string[][] = []
      while (i < lines.length && lines[i].includes('|')) {
        rows.push(cells(lines[i]))
        i += 1
      }
      blocks.push(
        <div key={`k${key++}`} className="md-table-wrap">
          <table className="md-table">
            <thead><tr>{head.map((h, n) => <th key={n}>{h}</th>)}</tr></thead>
            <tbody>
              {rows.map((r, rn) => (
                <tr key={rn}>{r.map((c, cn) => <td key={cn}>{c}</td>)}</tr>
              ))}
            </tbody>
          </table>
        </div>,
      )
      continue
    }

    // blank lines separate paragraphs
    if (!line.trim()) {
      i += 1
      continue
    }

    const para: string[] = []
    while (i < lines.length && lines[i].trim()
           && !/^\s*[-*]\s+/.test(lines[i]) && !/^\s*\d+\.\s+/.test(lines[i])
           && !lines[i].trimStart().startsWith('```')) {
      para.push(lines[i])
      i += 1
    }
    blocks.push(
      <p key={`k${key++}`} className={lead && !blocks.length ? 'statement md-lead' : 'md-p'}>{inline(para.join(' '), `k${key}`)}</p>,
    )
  }

  return <div className="md">{blocks}</div>
}
