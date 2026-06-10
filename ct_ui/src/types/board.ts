import type { Card } from './card'

export interface Board {
  id: string
  name: string
  icon: string
  position: number
  group_id?: string | null
  cards: Card[]
}

export interface BoardGroup { id: string; name: string; position: number }

export interface LibraryItem { key: string; label: string; icon: string; desc: string }
export interface LibraryGroup { group: string; items: LibraryItem[] }

export interface ReorderItem { id: string; position: number }

export interface Prefs {
  theme: 'calm' | 'precise' | 'soft'
  accent: string
  density: 'comfortable' | 'compact'
  chat_side: 'right' | 'left'
  rail_open: boolean
  chat_open: boolean
  dotgrid: boolean
}
export type PrefsUpdate = Partial<Prefs>
