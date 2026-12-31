import { useId, useState } from 'react'
import { useMediaQuery } from '../../hooks/useMediaQuery'
import { useToastStore } from '../../store/toast'
import { Button } from '../ui/Button'
import { PageHead } from '../ui/PageHead'
import { RuleList } from '../ui/RuleList'
import { SidePanel } from '../ui/SidePanel'
import { Statement } from '../ui/Statement'
import { RulePanel } from './RulePanel'
import type { Rule } from '../../types/rule'

/** Shown until there is a rules API. */
const SAMPLE_RULES: Rule[] = [
  { id: 'r1', sentence: 'When **days of cover** is under **2 days**, notify the planner.', mode: 'auto', enabled: true, last_run_note: 'last ran 8m ago for SKU-9402' },
  { id: 'r2', sentence: 'When **count variance** is over **1.5%**, open a count task.', mode: 'auto', enabled: true, last_run_note: 'last ran 3h ago for Aisle 12' },
  { id: 'r3', sentence: 'Every **Monday**, build the weekly ops digest.', mode: 'auto', enabled: true, last_run_note: 'last ran Monday · 8 metrics, 2 at risk' },
  {
    id: 'r4', sentence: 'When a **lane** runs over **6 hours** late, propose a re-route and ask me first.', mode: 'ask_first', enabled: false,
    suggested: true, suggested_reason: 'You re-routed CHI → DEN by hand twice this month.',
  },
]

/** What Beacon may do without asking. A preview: the rules are samples kept on this page,
 *  nothing runs them, and leaving the page forgets the changes. */
export function RulesPage() {
  const [rules, setRules] = useState(SAMPLE_RULES)
  /** The rule in the panel, or null for a new one. */
  const [editId, setEditId] = useState<string | null>(null)
  // Counts the panel's fresh starts, so it opens empty after a save.
  const [round, setRound] = useState(0)
  // Only read where the panel is a drawer.
  const [open, setOpen] = useState(false)
  const narrow = useMediaQuery('(max-width: 1100px)')
  const push = useToastStore((s) => s.push)

  const on = rules.filter((r) => r.enabled && !r.suggested).length
  const suggested = rules.filter((r) => r.suggested).length
  const editing = rules.find((r) => r.id === editId)

  const patch = (id: string, p: Partial<Rule>) => setRules((all) => all.map((r) => (r.id === id ? { ...r, ...p } : r)))
  const show = (id: string | null) => {
    setEditId(id)
    setRound((n) => n + 1)
    setOpen(true)
  }
  const close = () => { setEditId(null); setRound((n) => n + 1); setOpen(false) }
  const save = (sentence: string, mode: Rule['mode']) => {
    if (editing) patch(editing.id, { sentence, mode })
    else {
      const rule: Rule = { id: `new-${round}`, sentence, mode, enabled: true }
      // after the reader's own rules, before what Beacon suggests
      setRules((all) => [...all.filter((r) => !r.suggested), rule, ...all.filter((r) => r.suggested)])
    }
    push('Rule saved in this preview', 'ok')
    close()
  }

  return (
    <>
      <div className="page-main scroll">
        <PageHead label={`AI rules · Preview · ${on} on${suggested ? ` · ${suggested} suggested` : ''}`}
          title="What Beacon may do without asking.">
          <Button onClick={() => show(null)}>New rule</Button>
        </PageHead>
        <p className="page-note">These are sample rules. Nothing here runs yet, and changes are lost when you leave the page.</p>
        {rules.length === 0 ? <p className="page-note">No rules yet.</p> : (
          <RuleList>
            {rules.map((r) => (
              <RuleRow key={r.id} rule={r} current={r.id === editId}
                onToggle={() => patch(r.id, { enabled: !r.enabled })}
                onEdit={() => show(r.id)}
                onAccept={() => patch(r.id, { suggested: false, suggested_reason: null, enabled: true })}
                onDismiss={() => setRules((all) => all.filter((x) => x.id !== r.id))} />
            ))}
          </RuleList>
        )}
      </div>
      <SidePanel label={editing ? 'Edit rule' : 'New rule'} className="rules-side" open={open} onClose={close}>
        <RulePanel key={`${editId}-${round}`} rule={editing} autoFocus={round > 0 && !narrow} onSave={save}
          onCancel={editing && !narrow ? close : undefined} />
      </SidePanel>
    </>
  )
}

function RuleRow({ rule: r, current, onToggle, onEdit, onAccept, onDismiss }: {
  rule: Rule
  /** Open in the panel. */
  current: boolean
  onToggle: () => void
  onEdit: () => void
  onAccept: () => void
  onDismiss: () => void
}) {
  // the buttons say the same on every row, so each is described by its rule
  const id = useId()
  const meta = r.suggested ? r.suggested_reason
    : [r.mode === 'auto' ? 'Runs on its own' : 'Asks first', r.last_run_note].filter(Boolean).join(' · ')
  return (
    <li className={'rule-row' + (r.suggested ? ' is-suggested' : '')} aria-current={current || undefined}>
      <div className="rule-row-text" id={id}>
        {r.suggested && <p className="label-line">Beacon suggests</p>}
        <Statement text={r.sentence} />
        {meta && <p className="rule-row-meta">{meta}</p>}
      </div>
      <div className="action-row">
        {r.suggested ? (
          <>
            <Button onClick={onAccept} aria-describedby={id}>Turn on</Button>
            <Button variant="outline" onClick={onDismiss} aria-describedby={id}>Dismiss</Button>
          </>
        ) : (
          <>
            <button type="button" className="rule-toggle" aria-pressed={r.enabled} aria-describedby={id} onClick={onToggle}>
              {r.enabled ? 'On' : 'Off'}
            </button>
            <Button variant="outline" onClick={onEdit} aria-describedby={id}>Edit</Button>
          </>
        )}
      </div>
    </li>
  )
}
