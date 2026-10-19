export type SchemaEnvironment = 'development' | 'test' | 'production';
export type SchemaStatus = 'ok' | 'missing' | 'drifted' | 'extra';

export interface SchemaInvariant {
  name: string;
  says: string;
  ok: boolean;
  count: number;
  rows: string[][];
  error?: string;
}

export interface SchemaCheckSummary {
  ok_overall: boolean;
  error?: string;
  ch_version?: string;
  objects?: number;
  ok?: number;
  missing?: string[];
  drifted_hand?: string[];
  drifted_generated?: string[];
  extra?: string[];
  file_mismatch?: string[];
  invariants?: SchemaInvariant[];
  ledger?: { versions: number; outside_tool: string[] } | null;
}

export interface SchemaTarget {
  id: string;
  connection_id: string;
  name: string;
  connection_name: string | null;
  host: string | null;
  environment: SchemaEnvironment;
  is_reference: boolean;
  ch_version: string | null;
  schema_version: string | null;
  last_check_at: string | null;
  last_check: SchemaCheckSummary | null;
  drift_count: number;
  bootstrap_status: unknown;
}

export interface SchemaTargetSuggestion {
  connection_id: string;
  name: string;
  host: string | null;
  user: string | null;
  enabled: boolean;
  designated_event_connection: boolean;
}

export interface SchemaObject {
  id: string;
  database: string;
  name: string;
  kind: string;
  layer?: string;
  origin?: string;
  origin_ref?: string | null;
  ddl_file?: string | null;
  generator?: string | null;
  owner?: string | null;
  description?: string | null;
  min_ch_version?: string | null;
  depends_on?: string[];
  retired_at?: string | null;
  status?: SchemaStatus;
  file_match?: boolean | null;
  checked_at?: string | null;
}

export interface SchemaObjectTargetState {
  target_id: string;
  target: string;
  status: SchemaStatus;
  file_match: boolean | null;
  live_ddl: string | null;
  live_ddl_hash: string | null;
  expected_ddl_hash: string | null;
  checked_at: string | null;
}

export interface SchemaObjectDetail extends SchemaObject {
  ddl: string | null;
  targets: SchemaObjectTargetState[];
  where_used: { type: string; id: string; name: string; role: string }[];
}

export interface SchemaRun {
  id: string;
  kind: string;
  change_id: string | null;
  direction: string | null;
  started_at: string;
  finished_at: string | null;
  ok: boolean | null;
  output: string | null;
  error: string | null;
}
