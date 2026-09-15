export type ConnType = 'db2' | 'postgres' | 'snowflake' | 'clickhouse';

export interface Connection {
  id: string;
  name: string;
  description?: string | null;
  conn_type: ConnType;
  enabled: boolean;
  params: Record<string, unknown>;
  has_secret: Record<string, boolean>;
  created_at: string;
  updated_at?: string | null;
}

export interface ConnectionCreate {
  name: string;
  description?: string | null;
  conn_type: ConnType;
  enabled?: boolean;
  fields: Record<string, unknown>;
}

export interface ConnectionUpdate {
  name?: string;
  description?: string | null;
  enabled?: boolean;
  fields?: Record<string, unknown>;
}
