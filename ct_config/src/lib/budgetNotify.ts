import type { Notification } from '../store/notifications';
import type { BudgetWriteResult } from '../types/budget';

type AddNotification = (n: Omit<Notification, 'id'>) => void;

/** Tell the user whether a saved budget reached ClickHouse (it is in Postgres either way). */
export function notifySaved(add: AddNotification, result: BudgetWriteResult, verb: string) {
  if (result.sync.status === 'synced') {
    add({ type: 'success', message: `Budget ${verb}.` });
  } else {
    add({
      type: 'warning',
      duration: 12000,
      message: `Budget ${verb}, but ClickHouse did not take it yet (${result.sync.error ?? 'unknown error'}). Use Resync on the Budgets page.`,
    });
  }
}
