import type { RefObject } from 'react'
import { Popover } from '../ui/Popover'
import { AccentPicker } from './AccentPicker'
import type { Prefs, PrefsUpdate } from '../../types/board'

function Seg<T extends string>({ value, options, onPick }: { value: T; options: T[]; onPick: (v: T) => void }) {
  return (
    <div className="set-seg">
      {options.map((o) => (
        <button key={o} type="button" aria-pressed={o === value}
          className={o === value ? 'on' : ''} onClick={() => onPick(o)}>{o}</button>
      ))}
    </div>
  )
}

export function SettingsPopover({ prefs, onChange, onClose, triggerRef }: {
  prefs: Prefs
  onChange: (patch: PrefsUpdate) => void
  onClose: () => void
  triggerRef?: RefObject<HTMLElement | null>
}) {
  return (
    <Popover onClose={onClose} triggerRef={triggerRef} role="dialog" className="settings-pop">
      <div className="set-row">
        <span style={{ fontSize: 12, fontWeight: 500, color: 'var(--text-faint)' }}>Your colour</span>
        <AccentPicker value={prefs.accent} onPick={(accent) => onChange({ accent })} />
      </div>
      <div className="set-row">
        <span style={{ fontSize: 12, fontWeight: 500, color: 'var(--text-faint)' }}>Density</span>
        <Seg value={prefs.density} options={['comfortable', 'compact']} onPick={(density) => onChange({ density })} />
      </div>
      <div className="set-row">
        <span style={{ fontSize: 12, fontWeight: 500, color: 'var(--text-faint)' }}>Chat side</span>
        <Seg value={prefs.chat_side} options={['right', 'left']} onPick={(chat_side) => onChange({ chat_side })} />
      </div>
    </Popover>
  )
}
