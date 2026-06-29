import { apiClient } from '../lib/api'

export interface EventTypeSummary { name: string; fields: { name: string; type: string }[] }

export function listEventTypes(): Promise<EventTypeSummary[]> {
  return apiClient.get<EventTypeSummary[]>('/event-types')
}
