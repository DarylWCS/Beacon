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
  has_ledger: boolean;
  pending: string[];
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

export type ChangeStatus = 'draft' | 'review' | 'approved' | 'applied' | 'failed' | 'rolled_back';
export type ChangeAction = 'create' | 'alter' | 'replace' | 'drop';
export type EnvSql = Partial<Record<SchemaEnvironment, string>>;

export interface ChangeEntry {
  object_id: string;
  kind: string;
  database: string;
  name: string;
  origin: string;
  action: ChangeAction;
  before_sql: string;
  after_sql: string;
  up: EnvSql;
  down: EnvSql;
  note: string | null;
}

export interface ChangeTargetState {
  target_id: string;
  target: string;
  environment: SchemaEnvironment;
  has_ledger: boolean;
  applied: boolean;
  latest: boolean;
}

export interface SchemaChange {
  id: string;
  title: string;
  description: string | null;
  status: ChangeStatus;
  migration_version: string | null;
  migration_file: string | null;
  created_by: string | null;
  approved_by: string | null;
  approved_at: string | null;
  created_at: string | null;
  updated_at: string | null;
  objects: ChangeEntry[];
  targets?: ChangeTargetState[];
  diff?: { object_id: string; diff: string }[];
  migration?: string | null;
}

export interface ChangeEntryIn {
  object_id?: string;
  kind?: string;
  database?: string;
  name?: string;
  action?: ChangeAction;
  after_sql?: string;
  up?: EnvSql;
  down?: EnvSql;
}

export interface ValidationProblem {
  level: 'error' | 'warning' | 'info';
  where: string;
  message: string;
}

export interface SchemaRelease {
  tag: string;
  migration_version: string;
  notes: string | null;
  created_by: string | null;
  created_at: string | null;
  snapshot_file: string | null;
}

export interface SchemaMigration {
  version: string;
  file: string;
  change_id: string | null;
  title: string | null;
  status: ChangeStatus | null;
  applied_on: string[];
}
