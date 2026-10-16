import { ApiError, apiClient } from './client';
import type {
  Budget, BudgetActivity, BudgetActivityUpdate, BudgetBulkResult, BudgetCreate, BudgetFilters,
  BudgetProblem, BudgetUpdate, BudgetWriteResult, ResyncResult, WarehouseList,
} from '../types/budget';

function query(filters: BudgetFilters): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(filters)) {
    if (v !== undefined && v !== '' && v !== false) p.set(k, String(v));
  }
  const s = p.toString();
  return s ? `?${s}` : '';
}

/** The problems a 409 / 422 carries: `detail.problems` on a single save, the body's
 *  `problems` on a bulk upload. Empty for any other error. */
export function problemsOf(err: unknown): BudgetProblem[] {
  if (!(err instanceof ApiError)) return [];
  const fromDetail = (err.detail as { problems?: BudgetProblem[] } | undefined)?.problems;
  const fromBody = (err.body as { problems?: BudgetProblem[] } | undefined)?.problems;
  return fromDetail ?? fromBody ?? [];
}

/** The readable message of a save error: the server's first sentence, not the JSON. */
export function messageOf(err: unknown): string {
  if (err instanceof ApiError) {
    const msg = (err.detail as { message?: string } | undefined)?.message;
    if (msg) return msg;
  }
  return err instanceof Error ? err.message : 'Request failed.';
}

export const budgetsApi = {
  list: (filters: BudgetFilters = {}) => apiClient.get<Budget[]>(`/budgets${query(filters)}`),
  getById: (id: string) => apiClient.get<Budget>(`/budgets/${id}`),
  create: (data: BudgetCreate) => apiClient.post<BudgetWriteResult>('/budgets', data),
  update: (id: string, data: BudgetUpdate) => apiClient.put<BudgetWriteResult>(`/budgets/${id}`, data),
  /** Soft delete; the server keeps a tombstone until ClickHouse has it. */
  delete: (id: string) => apiClient.delete(`/budgets/${id}`),
  bulk: (rows: BudgetCreate[], dryRun: boolean) =>
    apiClient.post<BudgetBulkResult>(`/budgets/bulk${dryRun ? '?dry_run=true' : ''}`, { rows }),
  resync: () => apiClient.post<ResyncResult>('/budgets/resync'),
  warehouses: () => apiClient.get<WarehouseList>('/budgets/warehouses'),
  templateUrl: () => `${import.meta.env.VITE_API_URL || '/api/v1'}/budgets/template.csv`,
};

export const budgetActivitiesApi = {
  list: () => apiClient.get<BudgetActivity[]>('/budget-activities'),
  getByCode: (code: string) => apiClient.get<BudgetActivity>(`/budget-activities/${code}`),
  create: (data: BudgetActivity) => apiClient.post<BudgetActivity>('/budget-activities', data),
  update: (code: string, data: BudgetActivityUpdate) =>
    apiClient.put<BudgetActivity>(`/budget-activities/${code}`, data),
  delete: (code: string) => apiClient.delete(`/budget-activities/${code}`),
};
