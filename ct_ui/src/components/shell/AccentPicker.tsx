import { useEffect, useRef, useState, type CSSProperties } from 'react'
import { Icon } from '../ui/Icon'
import { ACCENT_PRESETS, accentOf, applyAccent, looksLikeWarning, onAccent } from '../../lib/theme'

/** A colour input fires on every movement of the pointer; save once it has rested. */
const SAVE_AFTER_MS = 300

export function AccentPicker({ value, onPick }: { value: string; onPick: (hex: string) => void }) {
  const [draft, setDraft] = useState<string | null>(null)
  const pending = useRef<{ hex: string; timer: number } | null>(null)
  const pick = useRef(onPick)
  useEffect(() => { pick.current = onPick })

  // closing the popover must not lose a colour that is still waiting to be saved
  useEffect(() => () => {
    if (!pending.current) return
    window.clearTimeout(pending.current.timer)
    pick.current(pending.current.hex)
    pending.current = null
  }, [])

  const save = (hex: string) => {
    if (pending.current) window.clearTimeout(pending.current.timer)
    pending.current = null
    setDraft(null)
    applyAccent(hex)   // over any preview, even when this is the colour already saved
    pick.current(hex)
  }
  const drag = (hex: string) => {
    if (pending.current) window.clearTimeout(pending.current.timer)
    setDraft(hex)
    applyAccent(hex)
    pending.current = { hex, timer: window.setTimeout(() => save(hex), SAVE_AFTER_MS) }
  }

  const current = draft ? accentOf(draft) : accentOf(value)
  const custom = !ACCENT_PRESETS.some((p) => p.hex === current)
  const swatch = (hex: string) => ({ background: hex, color: onAccent(hex), '--swatch': hex }) as CSSProperties

  return (
    <>
      <div className="set-swatches" role="group" aria-label="Your colour">
        {ACCENT_PRESETS.map((p) => (
          <button key={p.hex} type="button" title={p.name} aria-label={p.name} aria-pressed={p.hex === current}
            className={'set-swatch' + (p.hex === current ? ' on' : '')} style={swatch(p.hex)}
            onClick={() => save(p.hex)}>
            {p.hex === current && <Icon name="check" size={14} stroke={3} />}
          </button>
        ))}
        <label className={'set-swatch set-swatch-custom' + (custom ? ' on' : '')} title="Custom colour"
          style={custom ? swatch(current) : undefined}>
          <Icon name={custom ? 'check' : 'plus'} size={14} stroke={custom ? 3 : 2} />
          <input type="color" aria-label="Custom colour" value={current.toLowerCase()}
            onChange={(e) => drag(e.target.value)} />
        </label>
      </div>
      {custom && looksLikeWarning(current) && (
        <p className="set-note" role="status">
          Close to the red and amber used for status, so shaded charts may look like warnings.
        </p>
      )}
    </>
  )
}
