import type { RefObject } from 'react'
import { Popover } from '../ui/Popover'
import type { Prefs, PrefsUpdate } from '../../types/board'

const ACCENTS = [
  'oklch(0.58 0.15 252)', 'oklch(0.55 0.13 215)', 'oklch(0.55 0.13 195)',
  'oklch(0.52 0.15 280)', 'oklch(0.5 0.05 250)',
]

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
        <span className="eyebrow" style={{ fontSize: 10.5, color: 'var(--text-faint)' }}>Theme</span>
        <Seg value={prefs.theme} options={['calm', 'precise', 'soft']} onPick={(theme) => onChange({ theme })} />
      </div>
      <div className="set-row">
        <span className="eyebrow" style={{ fontSize: 10.5, color: 'var(--text-faint)' }}>Accent</span>
        <div className="set-swatches">
          {ACCENTS.map((a, i) => (
            <button key={a} type="button" aria-label={`Accent ${i + 1}`}
              className={'set-swatch' + (a === prefs.accent ? ' on' : '')}
              style={{ background: a }} onClick={() => onChange({ accent: a })} />
          ))}
        </div>
      </div>
      <div className="set-row">
        <span className="eyebrow" style={{ fontSize: 10.5, color: 'var(--text-faint)' }}>Density</span>
        <Seg value={prefs.density} options={['comfortable', 'compact']} onPick={(density) => onChange({ density })} />
      </div>
      <div className="set-row">
        <span className="eyebrow" style={{ fontSize: 10.5, color: 'var(--text-faint)' }}>Chat side</span>
        <Seg value={prefs.chat_side} options={['right', 'left']} onPick={(chat_side) => onChange({ chat_side })} />
      </div>
      <div className="set-row set-row-h">
        <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-soft)' }}>Dotted grid</span>
        <button type="button" role="switch" aria-checked={prefs.dotgrid} aria-label="Dotted grid"
          className={'set-toggle' + (prefs.dotgrid ? ' on' : '')} onClick={() => onChange({ dotgrid: !prefs.dotgrid })}><i /></button>
      </div>
    </Popover>
  )
}
