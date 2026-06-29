import { apiClient } from '../lib/api'

export interface AccumulatorSummary { id: string; display_name: string; type: string }

export function listAccumulators(): Promise<AccumulatorSummary[]> {
  return apiClient.get<AccumulatorSummary[]>('/accumulators')
}
