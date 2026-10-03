export type AccumulatorType = 'COUNT' | 'SUM' | 'AVG' | 'MIN' | 'MAX' | 'LAST' | 'DISTINCT';
export type SourceKind = 'event' | 'view';
export type DetailLevel = '1m' | '15m' | '1h' | '1d';
export type BuildStatus = 'draft' | 'live' | 'error';

export interface EventSource {
  event_type: string;
  field: string;
}

/** A column the measure can be split by. `as` is its name in the view (e.g. warehouse_code). */
export interface Breakdown {
  field: string;
  as?: string | null;
}

export interface MeasureDefinition {
  display_name: string;
  type: AccumulatorType;
  source_kind: SourceKind;
  event_sources: EventSource[];
  source_view: string | null;
  value_column: string | null;
  time_column: string;
  detail_level: DetailLevel;
  is_snapshot: boolean;
  filter: string;
  group_by: Breakdown[];
  /** null = automatic: on when a metric uses the measure. */
  preaggregate: boolean | null;
  refresh_minutes: number | null;
  owner: string | null;
  definition: string | null;
  standard_ref: string | null;
}

export interface Accumulator extends MeasureDefinition {
  id: string;
  definition_version: number;
  changed_at: string | null;
  build_status: BuildStatus;
  build_error: string | null;
  built_at: string | null;
  built_mode: 'view' | 'preagg' | null;
  view_name: string;
  effective_preaggregate: boolean | null;
  effective_refresh_minutes: number | null;
  created_at: string;
  updated_at: string | null;
}

export type AccumulatorCreate = MeasureDefinition & { id: string };
export type AccumulatorUpdate = Partial<MeasureDefinition>;

export interface SourceColumn {
  name: string;
  type: string;
  numeric: boolean;
  temporal: boolean;
}

/** Something a measure can read: a dv_/rv_ view, or an event type. */
export interface MeasureSource {
  kind: SourceKind;
  name: string;
  label: string;
  table?: string;
  columns: SourceColumn[];
}

export interface MeasurePreview {
  sql: string;
  columns: { name: string; type: string }[];
  rows: unknown[][];
  total_7d: number | null;
  detail_level: DetailLevel;
  would_preaggregate: boolean;
  refresh_minutes: number | null;
  warnings: string[];
}

export interface BuildAllResult {
  built: string[];
  errors: Record<string, string>;
}
