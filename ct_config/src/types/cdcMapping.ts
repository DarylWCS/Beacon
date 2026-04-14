export type CDCOperation = 'INSERT' | 'UPDATE' | 'DELETE';

export interface FieldMapping {
  source_column: string;
  target_field: string;
  transform: string | null;
}

export interface ComputedField {
  target_field: string;
  expression: string;
}

export interface LookupJoinColumn {
  source_column: string;
  lookup_column: string;
}

export interface LookupFieldMapping {
  lookup_column: string;
  target_field: string;
  transform: string | null;
}

export interface EventLookup {
  lookup_schema: string;
  lookup_table: string;
  join_columns: LookupJoinColumn[];
  field_mappings: LookupFieldMapping[];
}

export interface CDCMapping {
  id: string;
  name: string;
  source_table: string;
  source_schema: string;
  operations: CDCOperation[];
  event_type: string;
  field_mappings: FieldMapping[];
  computed_fields: ComputedField[];
  lookups: EventLookup[];
  change_columns: string[];
  row_filter: string;
  trigger_field: string | null;
  trigger_from: string | null;
  trigger_to: string | null;
  active: boolean;
  description: string;
  created_at: string;
  updated_at: string | null;
}

export interface CDCMappingCreate {
  name: string;
  source_table: string;
  source_schema: string;
  operations: CDCOperation[];
  event_type: string;
  field_mappings: FieldMapping[];
  computed_fields?: ComputedField[];
  lookups?: EventLookup[];
  change_columns?: string[];
  row_filter?: string;
  trigger_field?: string | null;
  trigger_from?: string | null;
  trigger_to?: string | null;
  active?: boolean;
  description?: string;
}

export interface CDCMappingUpdate {
  name?: string;
  source_table?: string;
  source_schema?: string;
  operations?: CDCOperation[];
  event_type?: string;
  field_mappings?: FieldMapping[];
  computed_fields?: ComputedField[];
  lookups?: EventLookup[];
  change_columns?: string[];
  row_filter?: string;
  trigger_field?: string | null;
  trigger_from?: string | null;
  trigger_to?: string | null;
  active?: boolean;
  description?: string;
}
