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
}

export interface MetricUpdate {
  display_name?: string;
  description?: string;
  formula?: string;
  unit?: string;
  thresholds?: Threshold | null;
  tags?: string[];
  benchmarks?: Benchmark[];
}
