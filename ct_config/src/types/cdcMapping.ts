export type CDCOperation = 'INSERT' | 'UPDATE' | 'DELETE';

export interface FieldMapping {
  source_column: string;
  target_field: string;
  transform: string | null;
}

export interface CDCMapping {
  id: string;
  name: string;
  source_table: string;
  source_schema: string;
  operations: CDCOperation[];
  event_type: string;
  field_mappings: FieldMapping[];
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
  active?: boolean;
  description?: string;
}
