export type ReportParamType = 'text' | 'number' | 'date' | 'date_range' | 'select';
export type ReportColumnFormat = 'text' | 'integer' | 'decimal' | 'percent' | 'date' | 'datetime';
export type ReportVisibility = 'system' | 'shared' | 'private';
export type SortDir = 'asc' | 'desc';

/** A date_range default: a preset name, or an inclusive from..to pair. */
export type DateRangeDefault = string | { from: string; to: string };

export interface ReportParam {
  name: string;
  label: string;
  type: ReportParamType;
  required: boolean;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  default: any;
  column: string | null;
  options: string[] | null;
  options_sql: string | null;
  help: string | null;
}

export interface ReportColumn {
  k: string;
  label: string;
  format: ReportColumnFormat;
  align: 'left' | 'right';
}

export interface ReportSort {
  column: string;
  dir: SortDir;
}

export interface ReportBase {
  name: string;
  description: string;
  category: string;
  sql: string;
  params: ReportParam[];
  columns: ReportColumn[];
  default_sort: ReportSort | null;
  row_limit: number;
  visibility: ReportVisibility;
}

export type ReportUpdate = ReportBase;

export interface ReportCreate extends ReportBase {
  id: string;
}

export interface Report extends ReportBase {
  id: string;
  owner: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface ReportRunRequest {
  params: Record<string, unknown>;
  sort?: ReportSort;
  offset?: number;
  limit?: number;
}

export interface ReportPreviewRequest extends ReportRunRequest {
  report: ReportBase;
}

export interface ReportRunResponse {
  columns: ReportColumn[];
  rows: unknown[][];
  offset: number;
  limit: number;
  has_more: boolean;
  elapsed_ms: number;
  applied: Record<string, unknown>;
}
