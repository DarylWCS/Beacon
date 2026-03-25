export type AccumulatorType = 'COUNT' | 'SUM' | 'AVG' | 'MIN' | 'MAX' | 'LAST' | 'RATE' | 'DISTINCT';

export interface Accumulator {
  id: string;
  display_name: string;
  type: AccumulatorType;
  source_field: string | null;
  filter: string;
  group_by: string[];
  created_at: string;
  updated_at: string | null;
}

export interface AccumulatorCreate {
  id: string;
  display_name: string;
  type: AccumulatorType;
  source_field?: string;
  filter?: string;
  group_by?: string[];
}

export interface AccumulatorUpdate {
  display_name?: string;
  type?: AccumulatorType;
  source_field?: string;
  filter?: string;
  group_by?: string[];
}
