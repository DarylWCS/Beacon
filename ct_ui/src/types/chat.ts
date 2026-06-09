import type { Card } from './card'

export interface ChatMessage {
  role: 'user' | 'assistant'
  text?: string
  steps?: string[]        // reasoning trace (revealed step by step)
  cardTitle?: string      // shows an "Added to board" chip
  cardIcon?: string
  chips?: string[]        // tappable suggestion chips (fallback / talk)
}

export interface AssistantResponse {
  trace: string[]
  reply: string
  card: Card | null
  chips: string[] | null
}
