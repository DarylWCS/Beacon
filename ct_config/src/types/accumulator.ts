export type AccumulatorType = 'COUNT' | 'SUM' | 'AVG' | 'MIN' | 'MAX' | 'LAST' | 'RATE' | 'DISTINCT';

export interface EventSource {
  event_type: string;
  field: string;
}

export interface Accumulator {
  id: string;
  display_name: string;
  type: AccumulatorType;
  event_sources: EventSource[];
  filter: string;
  group_by: string[];
  created_at: string;
  updated_at: string | null;
}

export interface AccumulatorCreate {
  id: string;
  display_name: string;
  type: AccumulatorType;
  event_sources?: EventSource[];
  filter?: string;
  group_by?: string[];
}

export interface AccumulatorUpdate {
  display_name?: string;
  type?: AccumulatorType;
  event_sources?: EventSource[];
  filter?: string;
  group_by?: string[];
}
