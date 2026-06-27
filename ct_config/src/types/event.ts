export interface EventField {
  name: string;
  type: 'string' | 'number' | 'boolean' | 'date';
}

export interface EventType {
  id: string;
  name: string;
  description: string;
  fields: EventField[];
  enable_current_table: boolean;
  current_entity_key: string[];
  current_version_field: string | null;
  created_at: string;
  updated_at: string | null;
}

export interface EventTypeCreate {
  name: string;
  description?: string;
  fields: EventField[];
  enable_current_table?: boolean;
  current_entity_key?: string[];
  current_version_field?: string | null;
}

export interface EventTypeUpdate {
  name?: string;
  description?: string;
  fields?: EventField[];
  enable_current_table?: boolean;
  current_entity_key?: string[];
  current_version_field?: string | null;
}
