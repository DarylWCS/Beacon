export type ColumnType = 'string' | 'integer' | 'decimal' | 'timestamp' | 'boolean';
export type Operation = 'set' | 'set_first' | 'increment' | 'max' | 'min';
export type SourceKind = 'literal' | 'event_field' | 'event_timestamp';

export interface ColumnRuleSource {
  kind: SourceKind;
  field?: string | null;
  value?: unknown;
}

export interface ColumnRule {
  event_type: string;
  op: Operation;
  source: ColumnRuleSource;
}

export interface EntityColumn {
  name: string;
  type: ColumnType;
  description?: string;
  rules: ColumnRule[];
}

// Legacy fields kept for backwards-compatibility with existing rows in the DB.
// These are no longer surfaced in the form (Scope 1).
export interface LifecycleEvent {
  name: string;
  event_type: string;
  timestamp_field?: string;
}

export interface TimingMetric {
  name: string;
  from_event: string;
  to_event: string;
  unit: string;
}

export interface EntityTracker {
  id: string;
  name: string;
  entity_type: string;
  /** @deprecated use key_fields */
  key_field: string;
  key_fields: string[];
  key_separator: string;
  group_by: string[];
  lifecycle_events: LifecycleEvent[];
  timing_metrics: TimingMetric[];
  output_event_type: string;
  columns: EntityColumn[];
  active: boolean;
  description: string;
  created_at: string;
  updated_at: string | null;
}

export interface EntityTrackerCreate {
  name: string;
  entity_type: string;
  /** @deprecated use key_fields */
  key_field?: string;
  key_fields?: string[];
  key_separator?: string;
  group_by?: string[];
  lifecycle_events?: LifecycleEvent[];
  timing_metrics?: TimingMetric[];
  output_event_type?: string;
  columns?: EntityColumn[];
  active?: boolean;
  description?: string;
}

export interface EntityTrackerUpdate {
  name?: string;
  entity_type?: string;
  /** @deprecated use key_fields */
  key_field?: string;
  key_fields?: string[];
  key_separator?: string;
  group_by?: string[];
  lifecycle_events?: LifecycleEvent[];
  timing_metrics?: TimingMetric[];
  output_event_type?: string;
  columns?: EntityColumn[];
  active?: boolean;
  description?: string;
}
