import { useState } from 'react'
import { usePhone } from './usePhone'
import type { Prefs, PrefsUpdate } from '../types/board'

type Panels = Pick<Prefs, 'rail_open' | 'chat_open'>

/**
 * Which panels are open: the boards list and the chat. On a wide screen that is the
 * saved preference. On a phone the chat covers the page and the list pushes it down, so
 * both start closed there and opening one is not saved: it would change the desktop too.
 */
export function usePanels(prefs: Prefs | undefined, save: (patch: PrefsUpdate) => void) {
  const phone = usePhone()
  const [onPhone, setOnPhone] = useState<Panels>({ rail_open: false, chat_open: false })

  const setPref = (patch: PrefsUpdate) => {
    if (!phone) { save(patch); return }
    const { rail_open, chat_open, ...rest } = patch
    setOnPhone((p) => ({ rail_open: rail_open ?? p.rail_open, chat_open: chat_open ?? p.chat_open }))
    if (Object.keys(rest).length > 0) save(rest)
  }
  return { phone, prefs: prefs && phone ? { ...prefs, ...onPhone } : prefs, setPref }
}
