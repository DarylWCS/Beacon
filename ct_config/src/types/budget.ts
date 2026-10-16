export type PeriodType = 'day' | 'week' | 'month';

export interface BudgetActivity {
  code: string;
  display_name: string;
  unit: string;
  compare_measure_id: string | null;
  description: string | null;
}

export type BudgetActivityUpdate = Partial<Omit<BudgetActivity, 'code'>>;

/** Decimal values travel as strings so nothing is lost to floating point. */
export interface BudgetCreate {
  company_code: string;
  facility_code: string;
  warehouse_code: string;
  section_code: string;        // '' = whole warehouse
  activity_code: string;
  period_type: PeriodType;
  period_start: string;        // YYYY-MM-DD
  budget_value: string;
  notes?: string | null;
}

export interface Budget extends BudgetCreate {
  id: string;
  tenant_id: number;
  period_end: string;          // exclusive
  period_label: string;
  daily_value: string;
  source: 'manual' | 'upload';
  updated_by: string | null;
  created_at: string | null;
  updated_at: string | null;
  synced_at: string | null;
}

export interface BudgetUpdate {
  budget_value?: string;
  notes?: string | null;
}

export interface SyncStatus {
  status: 'synced' | 'pending';
  error: string | null;
}

export interface BudgetWriteResult {
  budget: Budget;
  sync: SyncStatus;
}

export interface BudgetProblem {
  row_index: number | null;
  field: string;
  message: string;
  conflicts_with: string | null;
}

export interface BudgetBulkResult {
  dry_run: boolean;
  created: number;
  updated: number;
  unchanged: number;
  problems: BudgetProblem[];
  sync: SyncStatus | null;
}

export interface ResyncResult {
  pushed: number;
  failed: number;
  purged: number;
  error: string | null;
}

export interface BudgetFilters {
  activity_code?: string;
  warehouse_code?: string;
  period_type?: string;
  from?: string;
  to?: string;
  unsynced?: boolean;
}

export interface WarehouseOption {
  company_code: string;
  facility_code: string;
  warehouse_code: string;
}

export interface WarehouseList {
  available: boolean;
  error: string | null;
  warehouses: WarehouseOption[];
}
