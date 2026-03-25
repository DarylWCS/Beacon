export interface EventField {
  name: string;
  type: 'string' | 'number' | 'boolean' | 'date';
}

export interface EventType {
  id: string;
  name: string;
  description: string;
  fields: EventField[];
  created_at: string;
  updated_at: string | null;
}

export interface EventTypeCreate {
  name: string;
  description?: string;
  fields: EventField[];
}

export interface EventTypeUpdate {
  name?: string;
  description?: string;
  fields?: EventField[];
}
