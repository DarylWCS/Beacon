import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { BudgetListPage } from './BudgetListPage';
import { BudgetCreatePage } from './BudgetCreatePage';
import { BudgetUploadPage } from './BudgetUploadPage';
import type { Budget, BudgetActivity } from '../../types/budget';

interface Call { method: string; path: string; body: unknown }
type Handler = (body: unknown, path: string) => { status: number; json?: unknown };

/** A fetch stub routing "METHOD /path" (path after /api/v1, query included) to a handler.
 *  A route key ending in '*' matches any path with that prefix. */
function stubApi(routes: Record<string, Handler>) {
  const calls: Call[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET';
    const path = url.replace(/^.*\/api\/v1/, '');
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ method, path, body });
    const key = `${method} ${path}`;
    const handler = routes[key] ?? Object.entries(routes).find(([k]) => k.endsWith('*') && key.startsWith(k.slice(0, -1)))?.[1];
    const res = handler ? handler(body, path) : { status: 404, json: { detail: `No stub for ${key}` } };
    return new Response(res.json === undefined ? null : JSON.stringify(res.json), {
      status: res.status, headers: { 'Content-Type': 'application/json' },
    });
  }));
  return calls;
}

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/budgets" element={<BudgetListPage />} />
          <Route path="/budgets/new" element={<BudgetCreatePage />} />
          <Route path="/budgets/upload" element={<BudgetUploadPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => { vi.unstubAllGlobals(); });

const ACTIVITIES: BudgetActivity[] = [
  { code: 'picks', display_name: 'Picks (shippers)', unit: 'shippers', compare_measure_id: 'picks_shippers', description: null },
  { code: 'pick_capacity', display_name: 'Picking capacity', unit: 'shippers', compare_measure_id: null, description: null },
];

function budget(over: Partial<Budget>): Budget {
  return {
    id: 'b1', tenant_id: 1, company_code: 'CLICK', facility_code: '1', warehouse_code: '01', section_code: '',
    activity_code: 'picks', period_type: 'month', period_start: '2026-10-01', period_end: '2026-11-01',
    period_label: 'Oct 2026', budget_value: '3100', daily_value: '100', source: 'manual', notes: null,
    updated_by: 'maya', created_at: null, updated_at: '2026-10-16T08:00:00Z', synced_at: '2026-10-16T08:00:01Z',
    ...over,
  };
}

const COMMON = {
  'GET /budget-activities': () => ({ status: 200, json: ACTIVITIES }),
  'GET /budgets/warehouses': () => ({ status: 200, json: {
    available: true, error: null,
    warehouses: [{ company_code: 'CLICK', facility_code: '1', warehouse_code: '01' }] } }),
};

describe('BudgetListPage', () => {
  it('lists budgets with unit, per day and sync state, and resyncs pending ones', async () => {
    const pending = budget({ id: 'b2', warehouse_code: '02', section_code: '03', synced_at: null, source: 'upload' });
    let resynced = false;
    const calls = stubApi({
      ...COMMON,
      'GET /budgets?unsynced=true': () => ({ status: 200, json: resynced ? [] : [pending] }),
      'GET /budgets': () => ({ status: 200, json: [budget({}), pending] }),
      'POST /budgets/resync': () => { resynced = true; return { status: 200, json: { pushed: 1, failed: 0, purged: 0, error: null } }; },
    });
    const user = userEvent.setup();
    renderAt('/budgets');

    const rows = await screen.findAllByRole('row');
    expect(rows).toHaveLength(3);
    expect(within(rows[1]).getByText('Oct 2026')).toBeInTheDocument();
    expect(within(rows[1]).getByText('whole warehouse')).toBeInTheDocument();
    expect(within(rows[1]).getByText('synced')).toBeInTheDocument();
    expect(within(rows[2]).getByText('pending')).toBeInTheDocument();
    expect(within(rows[2]).getByText('03')).toBeInTheDocument();

    const banner = await screen.findByRole('status');
    expect(banner).toHaveTextContent('1 budget change(s) are saved but not yet in ClickHouse');
    await user.click(within(banner).getByRole('button', { name: /resync/i }));
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.path === '/budgets/resync')).toBe(true));
    await waitFor(() => expect(screen.queryByRole('status')).not.toBeInTheDocument());
  });
});

describe('BudgetForm', () => {
  it('snaps a month start to the 1st and shows a server overlap', async () => {
    const calls = stubApi({
      ...COMMON,
      'POST /budgets': () => ({ status: 409, json: { detail: {
        message: 'overlaps the existing month Oct 2026 budget for the whole warehouse; the two would be counted twice',
        problems: [{ row_index: null, field: 'period_start', message: 'overlaps the existing month Oct 2026 budget for the whole warehouse; the two would be counted twice', conflicts_with: 'b1' }],
      } } }),
    });
    const user = userEvent.setup();
    renderAt('/budgets/new');

    await screen.findByRole('option', { name: /warehouse 01/ });
    await user.selectOptions(screen.getByLabelText('Warehouse'), 'CLICK|1|01');
    await user.selectOptions(screen.getByLabelText('Activity'), 'picks');
    const start = screen.getByLabelText('Period start');
    await user.clear(start);
    await user.type(start, '2026-10-17');
    await user.tab();                                  // blur snaps to the 1st
    expect(start).toHaveValue('2026-10-01');
    await user.type(screen.getByLabelText('Budget value'), '3100');
    expect(screen.getByText('about 100 a day')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /create budget/i }));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('counted twice');
    const post = calls.find((c) => c.method === 'POST' && c.path === '/budgets');
    expect(post?.body).toMatchObject({ company_code: 'CLICK', facility_code: '1', warehouse_code: '01',
      section_code: '', activity_code: 'picks', period_type: 'month', period_start: '2026-10-01', budget_value: '3100' });
  });

  it('does not send a budget with a bad value', async () => {
    const calls = stubApi({ ...COMMON });
    const user = userEvent.setup();
    renderAt('/budgets/new');
    await screen.findByRole('option', { name: /warehouse 01/ });
    await user.type(screen.getByLabelText('Budget value'), '1.23456');
    await user.click(screen.getByRole('button', { name: /create budget/i }));
    expect(await screen.findByText('at most 4 decimal places')).toBeInTheDocument();
    expect(calls.some((c) => c.method === 'POST')).toBe(false);
  });
});

const HEADER = 'company_code,facility_code,warehouse_code,section_code,activity_code,period_type,period_start,budget_value,notes';

function csv(text: string) {
  return new File([text], 'budgets.csv', { type: 'text/csv' });
}

describe('BudgetUploadPage', () => {
  it('keeps Apply disabled while the file has problems and sends nothing', async () => {
    const calls = stubApi({});
    const user = userEvent.setup();
    renderAt('/budgets/upload');
    await user.upload(screen.getByLabelText('CSV file'), csv(`${HEADER}\nCLICK,1,01,,picks,month,2026-11-02,5,\n`));
    expect(await screen.findByRole('alert')).toHaveTextContent('1 problem(s)');
    // the row's own problem sits on its row in the preview
    const row = screen.getAllByRole('row')[1];
    expect(within(row).getByText(/did you mean 2026-11-01/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /apply/i })).toBeDisabled();
    expect(calls.some((c) => c.path.startsWith('/budgets/bulk'))).toBe(false);
  });

  it('lists the server problems of a dry run', async () => {
    stubApi({
      'POST /budgets/bulk?dry_run=true': () => ({ status: 200, json: {
        dry_run: true, created: 0, updated: 0, unchanged: 0, sync: null,
        problems: [{ row_index: 1, field: 'activity_code', message: "unknown activity 'pickz'", conflicts_with: null }] } }),
    });
    const user = userEvent.setup();
    renderAt('/budgets/upload');
    await user.upload(screen.getByLabelText('CSV file'), csv(`${HEADER}\nCLICK,1,01,,pickz,month,2026-11-01,5,\n`));
    expect(await screen.findByText("unknown activity 'pickz'")).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /apply/i })).toBeDisabled();
  });

  it('checks a clean file with a dry run, then applies it', async () => {
    const calls = stubApi({
      'POST /budgets/bulk?dry_run=true': () => ({ status: 200, json: { dry_run: true, created: 2, updated: 0, unchanged: 0, problems: [], sync: null } }),
      'POST /budgets/bulk': () => ({ status: 200, json: { dry_run: false, created: 2, updated: 0, unchanged: 0, problems: [], sync: { status: 'synced', error: null } } }),
      ...COMMON,
      'GET /budgets*': () => ({ status: 200, json: [] }),
    });
    const user = userEvent.setup();
    renderAt('/budgets/upload');
    await user.upload(screen.getByLabelText('CSV file'), csv(
      `${HEADER}\nCLICK,1,01,,picks,month,2026-11-01,250000,\nCLICK,1,01,03,pick_capacity,week,2026-11-02,70000,\n`));
    expect(await screen.findByText(/Checked: 2 new, 0 changed, 0 unchanged/)).toBeInTheDocument();
    const apply = screen.getByRole('button', { name: /apply 2 row/i });
    await waitFor(() => expect(apply).toBeEnabled());
    await user.click(apply);
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.path === '/budgets/bulk')).toBe(true));
    const sent = calls.find((c) => c.path === '/budgets/bulk')?.body as { rows: unknown[] };
    expect(sent.rows).toHaveLength(2);
    expect(await screen.findByText('Budgets')).toBeInTheDocument();     // back on the list
  });
});
