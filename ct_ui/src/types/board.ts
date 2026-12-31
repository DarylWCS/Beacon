import type { Card } from './card'

/** A value chosen once on a board and fed to its cards (ct_api BoardVariable). `date`
 *  ends metric windows at that day; any other key is a breakdown such as facility. */
export interface BoardVariable { key: string; label?: string | null; value?: string | null }

export interface Board {
  id: string
  name: string
  icon: string
  position: number
  group_id?: string | null
  variables?: BoardVariable[]
  cards: Card[]
}

export interface BoardGroup { id: string; name: string; position: number }

export interface LibraryItem { key: string; label: string; icon: string; desc: string }
export interface LibraryGroup { group: string; items: LibraryItem[] }

export interface ReorderItem { id: string; position: number }

export interface Prefs {
  /** Still stored by the API, no longer applied: Beacon has one theme. */
  theme: 'calm' | 'precise' | 'soft'
  /** The user's colour, #rrggbb. Rows from before the picker hold an oklch() default,
   *  which reads as "not chosen" (lib/theme.ts). */
  accent: string
  density: 'comfortable' | 'compact'
  chat_side: 'right' | 'left'
  rail_open: boolean
  chat_open: boolean
  /** Still stored by the API, no longer applied: the dot grid was removed. */
  dotgrid: boolean
}
export type PrefsUpdate = Partial<Prefs>
