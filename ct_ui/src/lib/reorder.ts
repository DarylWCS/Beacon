import { arrayMove } from '@dnd-kit/sortable'
import type { Card } from '../types/card'

/** Move `activeId` to `overId`'s slot, returning a new array with dense 0..n-1 positions. */
export function reorderCards(cards: Card[], activeId: string, overId: string): Card[] {
  if (activeId === overId) return cards
  const from = cards.findIndex((c) => c.id === activeId)
  const to = cards.findIndex((c) => c.id === overId)
  if (from === -1 || to === -1) return cards
  return arrayMove(cards, from, to).map((c, i) => ({ ...c, position: i }))
}
