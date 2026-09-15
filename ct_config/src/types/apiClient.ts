export interface ApiClient {
  id: string;
  name: string;
  description: string | null;
  enabled: boolean;
  key_prefix: string;
  scopes: string[];
  rate_limit_per_min: number;
  max_result_rows: number;
  revoked_at: string | null;
  last_used_at: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface ApiClientCreate {
  name: string;
  description?: string;
  scopes: string[];
  rate_limit_per_min?: number;
  max_result_rows?: number;
}

export interface ApiClientCreated extends ApiClient {
  api_key: string;
}
