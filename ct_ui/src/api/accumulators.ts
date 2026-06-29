import { apiClient } from '../lib/api'

export interface AccumulatorSummary {
  id: string; display_name: string; type: string
  event_sources: { event_type: string; field: string }[]
}

export function listAccumulators(): Promise<AccumulatorSummary[]> {
  return apiClient.get<AccumulatorSummary[]>('/accumulators')
}
