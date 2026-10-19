export interface ApiClient {
  id: string;
  name: string;
  description: string | null;
  enabled: boolean;
  key_prefix: string;
  scopes: string[];
  rate_limit_per_min: number;
  max_result_rows: number;
  /** ct-odata: rows per page, widest date window on a fact/detail set, exposure database */
  odata_page_size: number;
  max_window_days: number;
  tenant_db: string;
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
  odata_page_size?: number;
  max_window_days?: number;
}

export interface ApiClientCreated extends ApiClient {
  api_key: string;
}
