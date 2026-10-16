import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { budgetActivitiesApi, budgetsApi } from '../api/budgets';
import type { BudgetActivity, BudgetActivityUpdate, BudgetCreate, BudgetFilters, BudgetUpdate } from '../types/budget';

const KEY = 'budgets';
const ACTIVITIES = 'budget-activities';

export function useBudgets(filters: BudgetFilters = {}) {
  return useQuery({ queryKey: [KEY, 'list', filters], queryFn: () => budgetsApi.list(filters) });
}

/** Rows written to Postgres that have not reached ClickHouse yet. */
export function useUnsyncedBudgets() {
  return useQuery({ queryKey: [KEY, 'list', { unsynced: true }], queryFn: () => budgetsApi.list({ unsynced: true }) });
}

export function useBudget(id: string | undefined) {
  return useQuery({ queryKey: [KEY, id], queryFn: () => budgetsApi.getById(id!), enabled: !!id });
}

export function useBudgetWarehouses() {
  return useQuery({ queryKey: [KEY, 'warehouses'], queryFn: () => budgetsApi.warehouses(), staleTime: 300_000 });
}

function useInvalidate() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: [KEY] });
}

export function useCreateBudget() {
  const invalidate = useInvalidate();
  return useMutation({ mutationFn: (data: BudgetCreate) => budgetsApi.create(data), onSuccess: invalidate });
}

export function useUpdateBudget() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: BudgetUpdate }) => budgetsApi.update(id, data),
    onSuccess: invalidate,
  });
}

export function useDeleteBudget() {
  const invalidate = useInvalidate();
  return useMutation({ mutationFn: (id: string) => budgetsApi.delete(id), onSuccess: invalidate });
}

export function useBulkBudgets() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ rows, dryRun }: { rows: BudgetCreate[]; dryRun: boolean }) => budgetsApi.bulk(rows, dryRun),
    onSuccess: (result) => { if (!result.dry_run) invalidate(); },
  });
}

export function useResyncBudgets() {
  const invalidate = useInvalidate();
  return useMutation({ mutationFn: () => budgetsApi.resync(), onSuccess: invalidate });
}

export function useBudgetActivities() {
  return useQuery({ queryKey: [ACTIVITIES], queryFn: () => budgetActivitiesApi.list() });
}

export function useBudgetActivity(code: string | undefined) {
  return useQuery({
    queryKey: [ACTIVITIES, code], queryFn: () => budgetActivitiesApi.getByCode(code!), enabled: !!code,
  });
}

export function useSaveBudgetActivity() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ code, data, isNew }: { code: string; data: BudgetActivity | BudgetActivityUpdate; isNew: boolean }) =>
      isNew ? budgetActivitiesApi.create(data as BudgetActivity) : budgetActivitiesApi.update(code, data),
    onSuccess: () => qc.invalidateQueries({ queryKey: [ACTIVITIES] }),
  });
}

export function useDeleteBudgetActivity() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (code: string) => budgetActivitiesApi.delete(code),
    onSuccess: () => qc.invalidateQueries({ queryKey: [ACTIVITIES] }),
  });
}
