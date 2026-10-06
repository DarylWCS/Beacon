export interface Threshold {
  red: string;
  amber: string;
  green: string;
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
  tags?: string[];
  benchmarks?: Benchmark[];
  compare_last_year?: boolean;
  owner?: string | null;
  standard_ref?: string | null;
}
