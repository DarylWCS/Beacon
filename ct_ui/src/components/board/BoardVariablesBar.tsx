import { useCallback, useEffect, useRef, useState } from 'react'
import { Popover } from '../ui/Popover'
import { Icon } from '../ui/Icon'
import { getDimensionValues } from '../../api/metrics'
import { useMetrics } from '../../hooks/useMetrics'
import { DATE_KEY, VARIABLE_CHOICES, variableLabel } from '../../lib/boardScope'
import type { BoardVariable } from '../../types/board'

const KEY_RE = /^[a-z][a-z0-9_]*$/
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** "23 Oct" for a board Date (YYYY-MM-DD), read as written. */
export function shortDay(iso: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso)
  return m ? `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]}` : iso
}

/** What a variable's button says after its name: the value, or what unset means. */
function shown(variable: BoardVariable): string {
  if (!variable.value) return variable.key === DATE_KEY ? 'Today' : 'All'
  return variable.key === DATE_KEY ? shortDay(variable.value) : variable.value
}

/** One variable: a date picker for the Date, otherwise a value typed or picked from what
 *  the board's metrics hold. A text value is applied on Enter or when the field loses
 *  focus, not on every keystroke, so the cards do not reload mid-word. */
function VariableField({ variable, suggest, onChange, onRemove }: {
  variable: BoardVariable
  suggest?: (key: string) => Promise<string[]>
  onChange: (value: string | null) => void
  onRemove: () => void
}) {
  const saved = variable.value ?? ''
  const [draft, setDraft] = useState(saved)
  const [options, setOptions] = useState<string[]>([])
  useEffect(() => setDraft(saved), [saved])
  useEffect(() => {
    if (!suggest || variable.key === DATE_KEY) return
    let live = true
    suggest(variable.key).then((v) => { if (live) setOptions(v) }).catch(() => {})
    return () => { live = false }
  }, [suggest, variable.key])

  const label = variableLabel(variable)
  const commit = (v: string) => { if (v.trim() !== saved) onChange(v.trim() || null) }
  const listId = `bv-options-${variable.key}`

  return (
    <div className="bv-field" data-set={saved ? 'true' : undefined}>
      <label htmlFor={`bv-${variable.key}`}>{label}</label>
      {variable.key === DATE_KEY ? (
        <>
          <input id={`bv-${variable.key}`} type="date" aria-label={label} value={saved}
            onChange={(e) => onChange(e.target.value || null)} />
          {!saved && <span className="bv-hint">Today</span>}
        </>
      ) : (
        <>
          <input id={`bv-${variable.key}`} aria-label={label} value={draft} list={listId} placeholder="All"
            onChange={(e) => setDraft(e.target.value)}
            onBlur={(e) => commit(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') commit(draft)
              if (e.key === 'Escape') setDraft(saved)
            }} />
          <datalist id={listId}>{options.map((o) => <option key={o} value={o} />)}</datalist>
        </>
      )}
      {saved && (
        <button type="button" className="bv-clear" aria-label={`Clear ${label}`} onClick={() => onChange(null)}>
          <Icon name="x" size={12} />
        </button>
      )}
      <button type="button" className="bv-remove" aria-label={`Remove ${label} variable`} onClick={onRemove}>
        <Icon name="trash" size={12} />
      </button>
    </div>
  )
}

/** One variable in the toolbar: an outlined button (`Facility · 1`) that opens its field. */
function VariableButton({ variable, suggest, onChange, onRemove }: {
  variable: BoardVariable
  suggest?: (key: string) => Promise<string[]>
  onChange: (value: string | null) => void
  onRemove: () => void
}) {
  const [open, setOpen] = useState(false)
  const anchor = useRef<HTMLDivElement>(null)
  const close = useCallback(() => setOpen(false), [])
  const label = variableLabel(variable)
  return (
    <div ref={anchor} style={{ position: 'relative' }}>
      <button type="button" className="bv-btn" data-set={variable.value ? 'true' : undefined}
        aria-expanded={open} aria-label={`${label}: ${shown(variable)}`} onClick={() => setOpen((o) => !o)}>
        <span className="bv-btn-name">{label}</span> · {shown(variable)}
      </button>
      {open && (
        <Popover onClose={close} triggerRef={anchor} className="menu-pop bv-pop">
          <VariableField variable={variable} suggest={suggest} onChange={onChange}
            onRemove={() => { setOpen(false); onRemove() }} />
        </Popover>
      )}
    </div>
  )
}

/** The board's variables (Date, Facility, ...): chosen once here, fed to every card.
 *  `metricIds` are the board's metrics; a variable suggests the values of the first one
 *  that is split that way. */
export function BoardVariablesBar({ variables, onChange, metricIds }: {
  variables: BoardVariable[]
  onChange: (next: BoardVariable[]) => void
  metricIds: string[]
}) {
  const metricsQ = useMetrics()
  const suggest = useCallback(async (key: string) => {
    const m = (metricsQ.data ?? []).find((x) => metricIds.includes(x.id) && x.breakdowns?.includes(key))
    return m ? getDimensionValues(m.id, key) : []
  }, [metricsQ.data, metricIds])
  const [adding, setAdding] = useState(false)
  const [custom, setCustom] = useState('')
  const anchor = useRef<HTMLDivElement>(null)
  const used = new Set(variables.map((v) => v.key))
  const choices = VARIABLE_CHOICES.filter((c) => !used.has(c.key))
  const customKey = custom.trim().toLowerCase()
  const customOk = KEY_RE.test(customKey) && !used.has(customKey)

  const add = (key: string, label?: string) => {
    onChange([...variables, { key, label: label ?? null, value: null }])
    setAdding(false)
    setCustom('')
  }
  const set = (key: string, value: string | null) =>
    onChange(variables.map((v) => (v.key === key ? { ...v, value } : v)))

  return (
    <div className="board-vars" role="group" aria-label="Board variables">
      {variables.map((v) => (
        <VariableButton key={v.key} variable={v} suggest={suggest}
          onChange={(value) => set(v.key, value)}
          onRemove={() => onChange(variables.filter((x) => x.key !== v.key))} />
      ))}
      <div ref={anchor} style={{ position: 'relative' }}>
        <button type="button" className="bv-add" onClick={() => setAdding((o) => !o)}
          title="Pick a date, facility or warehouse once and every card on the board follows it">
          <Icon name="plus" size={13} />Variable
        </button>
        {adding && (
          <Popover onClose={() => setAdding(false)} triggerRef={anchor} className="menu-pop bv-menu">
            {choices.map((c) => (
              <button key={c.key} type="button" onClick={() => add(c.key, c.label)}>{c.label}</button>
            ))}
            <form className="bv-custom" onSubmit={(e) => { e.preventDefault(); if (customOk) add(customKey) }}>
              <input aria-label="Other breakdown" placeholder="Other breakdown…" value={custom}
                onChange={(e) => setCustom(e.target.value)} />
              <button type="submit" disabled={!customOk}>Add</button>
            </form>
          </Popover>
        )}
      </div>
    </div>
  )
}
