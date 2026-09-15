export type LoadMode = 'full_refresh' | 'incremental' | 'snapshot_append' | 'cdc';
export type TargetType = 'postgres' | 'snowflake' | 'clickhouse';
export type RunStatus = 'running' | 'success' | 'failed' | 'cancelled';
export type TriggeredBy = 'schedule' | 'manual' | 'api';

export interface BatchFeedColumn {
  id?: number;
  source_column: string;
  source_type: string | null;
  target_column: string;
  target_type: string;
  transform: string | null;
  nullable: boolean;
  is_primary_key: boolean;
  ordinal: number;
}

export interface BatchFeed {
  id: string;
  name: string;
  description: string | null;
  source_type: string;
  source_config: Record<string, unknown>;
  source_connection_id?: string | null;
  target_type: TargetType;
  target_config: Record<string, unknown>;
  target_connection_id?: string | null;
  target_schema: string;
  target_table: string;
  load_mode: LoadMode;
  watermark_column: string | null;
  watermark_value: string | null;
  snapshot_date_column: string | null;
  primary_key_columns: string[];
  schedule_cron: string | null;
  enabled: boolean;
  batch_size: number;
  auto_create_target: boolean;
  /** cdc only: write the append-only <table>_raw history table */
  keep_history: boolean;
  /** cdc only: TTL on <table>_raw in months; null keeps forever */
  retention_months: number | null;
  columns: BatchFeedColumn[];
  created_at: string;
  updated_at: string | null;
}

export interface BatchFeedCreate {
  name: string;
  description?: string | null;
  source_type: string;
  source_config: Record<string, unknown>;
  source_connection_id?: string | null;
  target_type?: TargetType;
  target_config?: Record<string, unknown>;
  target_connection_id?: string | null;
  target_schema: string;
  target_table: string;
  load_mode: LoadMode;
  watermark_column?: string | null;
  snapshot_date_column?: string | null;
  primary_key_columns?: string[];
  schedule_cron?: string | null;
  enabled?: boolean;
  batch_size?: number;
  auto_create_target?: boolean;
  keep_history?: boolean;
  retention_months?: number | null;
  columns: BatchFeedColumn[];
}

export type BatchFeedUpdate = Partial<BatchFeedCreate>;

export interface BatchFeedRunConfigSnapshot {
  source_type?: string;
  source_config?: Record<string, unknown>;
  target_type?: TargetType;
  target_config?: Record<string, unknown>;
  target_schema?: string;
  target_table?: string;
  load_mode?: LoadMode;
  watermark_column?: string | null;
  snapshot_date_column?: string | null;
  primary_key_columns?: string[];
  schedule_cron?: string | null;
  batch_size?: number;
  auto_create_target?: boolean;
  keep_history?: boolean;
  retention_months?: number | null;
  column_count?: number;
  feed_updated_at?: string | null;
}

export interface BatchFeedRun {
  id: number;
  feed_id: string;
  started_at: string;
  finished_at: string | null;
  status: RunStatus;
  rows_read: number;
  rows_written: number;
  watermark_before: string | null;
  watermark_after: string | null;
  error_message: string | null;
  triggered_by: TriggeredBy;
  config_snapshot: BatchFeedRunConfigSnapshot;
}

export interface DiscoveredColumn {
  name: string;
  type: string;
  nullable: boolean;
}
