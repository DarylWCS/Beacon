export interface LifecycleEvent {
  name: string;
  event_type: string;
  timestamp_field: string;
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
  key_field: string;
  group_by: string[];
  lifecycle_events: LifecycleEvent[];
  timing_metrics: TimingMetric[];
  output_event_type: string;
  active: boolean;
  description: string;
  created_at: string;
  updated_at: string | null;
}

export interface EntityTrackerCreate {
  name: string;
  entity_type: string;
  key_field: string;
  group_by?: string[];
  lifecycle_events: LifecycleEvent[];
  timing_metrics?: TimingMetric[];
  output_event_type: string;
  active?: boolean;
  description?: string;
}

export interface EntityTrackerUpdate {
  name?: string;
  entity_type?: string;
  key_field?: string;
  group_by?: string[];
  lifecycle_events?: LifecycleEvent[];
  timing_metrics?: TimingMetric[];
  output_event_type?: string;
  active?: boolean;
  description?: string;
}
