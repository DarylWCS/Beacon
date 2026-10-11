export interface Threshold {
  red: string;
  amber: string;
  green: string;
}

/** A company's own thresholds, overriding the metric's for that company. */
export interface CompanyThreshold extends Threshold {
  tenant_id: number;
  company_code: string;
}

export interface Benchmark {
  name: string;
  value: number;
  description: string;
}

export interface Metric {
  id: string;
  display_name: string;
  description: string;
  formula: string;
  unit: string;
  thresholds: Threshold | null;
  /** Per-company overrides of `thresholds` (absent from an API before tenancy phase 3). */
  company_thresholds?: CompanyThreshold[];
  tags: string[];
  benchmarks: Benchmark[];
  // Optional: an API from before metric definitions (and the mock data) omits them.
  compare_last_year?: boolean;
  owner?: string | null;
  standard_ref?: string | null;
  /** Goes up when the formula changes. */
  definition_version?: number;
  changed_at?: string | null;
  /** Breakdowns every measure in the formula shares. */
  breakdowns?: string[];
  /** The coarsest detail level among its measures; a card cannot be finer. */
  detail_level?: string | null;
  /** Measures whose automatic pre-aggregation this save switched, and rebuilt. */
  rebuilt_measures?: string[];
  created_at: string;
  updated_at: string | null;
}

export interface MetricCreate {
  id: string;
  display_name: string;
  description?: string;
  formula: string;
  unit?: string;
  thresholds?: Threshold;
  company_thresholds?: CompanyThreshold[];
  tags?: string[];
  benchmarks?: Benchmark[];
  compare_last_year?: boolean;
  owner?: string | null;
  standard_ref?: string | null;
}

export interface MetricUpdate {
  display_name?: string;
  description?: string;
  formula?: string;
  unit?: string;
  thresholds?: Threshold | null;
  company_thresholds?: CompanyThreshold[];
  tags?: string[];
  benchmarks?: Benchmark[];
  compare_last_year?: boolean;
  owner?: string | null;
  standard_ref?: string | null;
}
