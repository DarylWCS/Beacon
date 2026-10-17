import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { ReportListPage } from './ReportListPage';
import { ReportCreatePage } from './ReportCreatePage';
import { ReportEditPage } from './ReportEditPage';
import { useNotificationStore } from '../../store/notifications';
import { seedReports, previewResult } from '../../mocks/reports';

interface Call { method: string; path: string; body: unknown }
type Handler = (body: unknown) => { status: number; json?: unknown };

/** A fetch stub routing "METHOD /path" (path after /api/v1) to a handler; records calls. */
function stubApi(routes: Record<string, Handler>) {
  const calls: Call[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET';
    const path = url.replace(/^.*\/api\/v1/, '');
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ method, path, body });
    const handler = routes[`${method} ${path}`];
    const res = handler ? handler(body) : { status: 404, json: { detail: `No stub for ${method} ${path}` } };
    return new Response(res.json === undefined ? null : JSON.stringify(res.json), {
      status: res.status,
      headers: { 'Content-Type': 'application/json' },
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
          <Route path="/reports" element={<ReportListPage />} />
          <Route path="/reports/new" element={<ReportCreatePage />} />
          <Route path="/reports/:id" element={<ReportEditPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('ReportListPage', () => {
  it('lists reports by category with visibility and criteria count', async () => {
    stubApi({ 'GET /reports': () => ({ status: 200, json: seedReports }) });
    renderAt('/reports');

    await screen.findByText('Cycle count variances');
    const rows = screen.getAllByRole('row');
    // header + 2 reports, Inventory before Operations
    expect(rows).toHaveLength(3);
    expect(within(rows[1]).getByText('Cycle count variances')).toBeInTheDocument();
    expect(within(rows[1]).getByText('private')).toBeInTheDocument();
    expect(within(rows[2]).getByText('Assignments by ship date')).toBeInTheDocument();
    expect(within(rows[2]).getByText('system')).toBeInTheDocument();
    expect(within(rows[2]).getByText('2')).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: /new report/i }).length).toBeGreaterThan(0);
  });
});

describe('ReportForm', () => {
  it('test run shows the rows and fills the columns', async () => {
    const calls = stubApi({ 'POST /reports/preview': () => ({ status: 200, json: previewResult }) });
    const user = userEvent.setup();
    renderAt('/reports/new');

    await user.type(screen.getByLabelText('Name'), 'Cases by warehouse');
    await user.type(screen.getByLabelText('SQL'), 'SELECT warehouse, cases FROM ct_reporting.dv_assignment');
    expect(screen.getByText(/learned from the sql/i)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /test run/i }));

    const results = await screen.findByTestId('report-results');
    expect(within(results).getByText('Warehouse')).toBeInTheDocument();
    expect(within(results).getByText('120')).toBeInTheDocument();
    expect(within(results).getByText(/2 rows in 42 ms/)).toBeInTheDocument();
    expect(within(results).getByText(/more rows available/)).toBeInTheDocument();

    expect(screen.getByLabelText('warehouse label')).toHaveValue('Warehouse');
    expect(screen.getByLabelText('cases format')).toHaveValue('integer');
    expect(screen.getByLabelText('cases align')).toHaveValue('right');

    const preview = calls.find((c) => c.path === '/reports/preview')!;
    expect(preview.body).toMatchObject({
      report: { name: 'Cases by warehouse', sql: 'SELECT warehouse, cases FROM ct_reporting.dv_assignment', columns: [] },
      params: {},
    });
  });

  it('saves a date_range criterion with a preset default in the API shape', async () => {
    const calls = stubApi({
      'POST /reports': (body) => ({
        status: 201,
        json: { ...(body as object), columns: previewResult.columns, owner: null, created_at: null, updated_at: null },
      }),
      'GET /reports': () => ({ status: 200, json: [] }),
    });
    const user = userEvent.setup();
    renderAt('/reports/new');

    await user.type(screen.getByLabelText('Name'), 'Shipped cases');
    expect(screen.getByLabelText('ID')).toHaveValue('shipped_cases');
    await user.clear(screen.getByLabelText('Category'));
    await user.type(screen.getByLabelText('Category'), 'Outbound');
    // user-event treats "{" as a key descriptor; "{{" types a literal brace.
    await user.type(
      screen.getByLabelText('SQL'),
      'SELECT warehouse, sum(cases) AS cases FROM ct_reporting.dv_assignment '
        + 'WHERE ship_date >= {{ship_from:DateTime} GROUP BY warehouse',
    );

    await user.click(screen.getByRole('button', { name: /add criterion/i }));
    await user.type(screen.getByLabelText('Criterion 1 name'), 'ship');
    await user.type(screen.getByLabelText('Criterion 1 label'), 'Shipped');
    await user.selectOptions(screen.getByLabelText('Criterion 1 type'), 'date_range');
    await user.selectOptions(screen.getByLabelText('Criterion 1 default'), 'last_7_days');
    await user.type(screen.getByLabelText('Criterion 1 help'), 'Ship date');

    await user.click(screen.getByRole('button', { name: /create report/i }));

    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.path === '/reports')).toBe(true));
    const saved = calls.find((c) => c.method === 'POST' && c.path === '/reports')!;
    expect(saved.body).toEqual({
      id: 'shipped_cases',
      name: 'Shipped cases',
      description: '',
      category: 'Outbound',
      sql: 'SELECT warehouse, sum(cases) AS cases FROM ct_reporting.dv_assignment WHERE ship_date >= {ship_from:DateTime} GROUP BY warehouse',
      params: [{
        name: 'ship', label: 'Shipped', type: 'date_range', required: false, default: 'last_7_days',
        column: null, options: null, options_sql: null, help: 'Ship date',
      }],
      columns: [],
      default_sort: null,
      row_limit: 500,
      visibility: 'shared',
    });
  });

  it('sends a custom date range default as from/to', async () => {
    const calls = stubApi({ 'POST /reports/preview': () => ({ status: 200, json: previewResult }) });
    const user = userEvent.setup();
    renderAt('/reports/new');

    await user.type(screen.getByLabelText('SQL'), 'SELECT 1 AS x FROM ct_reporting.dv_assignment');
    await user.click(screen.getByRole('button', { name: /add criterion/i }));
    await user.type(screen.getByLabelText('Criterion 1 name'), 'period');
    await user.type(screen.getByLabelText('Criterion 1 label'), 'Period');
    await user.selectOptions(screen.getByLabelText('Criterion 1 type'), 'date_range');
    await user.selectOptions(screen.getByLabelText('Criterion 1 default'), 'custom');
    await user.type(screen.getByLabelText('Criterion 1 default from'), '2026-10-01');
    await user.type(screen.getByLabelText('Criterion 1 default to'), '2026-10-07');
    await user.click(screen.getByRole('button', { name: /test run/i }));

    await screen.findByTestId('report-results');
    const preview = calls.find((c) => c.path === '/reports/preview')!;
    expect(preview.body).toMatchObject({
      params: { period: { from: '2026-10-01', to: '2026-10-07' } },
      report: { params: [{ name: 'period', default: { from: '2026-10-01', to: '2026-10-07' } }] },
    });
  });

  it('refuses a placeholder criterion that is neither required nor defaulted', async () => {
    const calls = stubApi({});
    const user = userEvent.setup();
    renderAt('/reports/new');

    await user.type(screen.getByLabelText('Name'), 'Bad');
    await user.type(screen.getByLabelText('SQL'), 'SELECT 1 AS x FROM ct_reporting.dv_assignment');
    await user.click(screen.getByRole('button', { name: /add criterion/i }));
    await user.type(screen.getByLabelText('Criterion 1 name'), 'wh');
    await user.type(screen.getByLabelText('Criterion 1 label'), 'Warehouse');
    await user.click(screen.getByRole('button', { name: /create report/i }));

    expect(await screen.findByText(/used in the sql as a placeholder/i)).toBeInTheDocument();
    expect(calls).toHaveLength(0);
  });

  it('shows the server 422 detail verbatim on save and on test run', async () => {
    const detail = "The report's query is not allowed: system.one is not readable.";
    stubApi({
      'GET /reports/assignments_by_ship_date': () => ({ status: 200, json: seedReports[0] }),
      'PUT /reports/assignments_by_ship_date': () => ({ status: 422, json: { detail } }),
      'POST /reports/preview': () => ({ status: 422, json: { detail } }),
    });
    const user = userEvent.setup();
    renderAt('/reports/assignments_by_ship_date');

    expect(await screen.findByText(/product-supplied/i)).toBeInTheDocument();
    // The learned columns drive the criterion's column select.
    expect(screen.getByLabelText('Criterion 1 column')).toHaveValue('ship_date');

    await user.click(screen.getByRole('button', { name: /update report/i }));
    const saveAlert = await screen.findByRole('alert');
    expect(saveAlert).toHaveTextContent('Not saved');
    expect(saveAlert).toHaveTextContent(detail);

    await user.click(screen.getByRole('button', { name: /test run/i }));
    await waitFor(() => expect(screen.getAllByRole('alert')).toHaveLength(2));
    const runAlert = screen.getAllByRole('alert')[0];
    expect(runAlert).toHaveTextContent('Test run failed');
    expect(runAlert).toHaveTextContent(detail);
  });

  it('shows the 409 detail when a report in use is deleted', async () => {
    const detail = 'Report is used by 2 cards: Ops board / Late shipments.';
    stubApi({
      'GET /reports/assignments_by_ship_date': () => ({ status: 200, json: seedReports[0] }),
      'DELETE /reports/assignments_by_ship_date': () => ({ status: 409, json: { detail } }),
    });
    const user = userEvent.setup();
    renderAt('/reports/assignments_by_ship_date');

    await user.click(await screen.findByRole('button', { name: /^delete$/i }));
    const deleteButtons = await screen.findAllByRole('button', { name: /^delete$/i });
    await user.click(deleteButtons[deleteButtons.length - 1]);

    await waitFor(() =>
      expect(useNotificationStore.getState().notifications.some((n) => n.message === detail)).toBe(true));
  });
});

describe('ReportForm sparkline columns', () => {
  const SQL = 'SELECT item_code AS key, toStartOfWeek(d, 1) AS bucket, sum(q) AS value '
    + 'FROM ct_reporting.dv_ship WHERE item_code IN {{keys:Array(String)} GROUP BY key, bucket';
  const trend = {
    k: 'trend', label: 'Trend', format: 'spark' as const, align: 'left' as const, spark_style: 'line' as const,
    series: { key: 'warehouse', bucket: 'week' as const, points: 12, sql: SQL.replace('{{', '{') },
  };

  it('adds one keyed on a report column, sends it with a test run and draws it', async () => {
    let previews = 0;
    const calls = stubApi({
      'POST /reports/preview': (body) => {
        previews += 1;
        const sent = (body as { report: { columns: { k: string }[] } }).report.columns;
        return previews === 1
          ? { status: 200, json: previewResult }
          : { status: 200, json: { ...previewResult, columns: [...previewResult.columns, ...sent],
              rows: [['01', 120, [1, 3, 2]], ['02', 75, [0, 0, 4]]] } };
      },
      'POST /reports': (body) => ({ status: 201, json: { ...(body as object), owner: null, created_at: null, updated_at: null } }),
      'GET /reports': () => ({ status: 200, json: [] }),
    });
    const user = userEvent.setup();
    renderAt('/reports/new');

    await user.type(screen.getByLabelText('Name'), 'Trend by warehouse');
    await user.type(screen.getByLabelText('SQL'), 'SELECT warehouse, cases FROM ct_reporting.dv_assignment');
    expect(screen.getByRole('button', { name: /add sparkline column/i })).toBeDisabled();
    await user.click(screen.getByRole('button', { name: /test run/i }));
    await screen.findByTestId('report-results');

    await user.click(screen.getByRole('button', { name: /add sparkline column/i }));
    expect(screen.getByLabelText('Sparkline key')).toHaveValue('warehouse');
    const sql = screen.getByLabelText('Sparkline SQL');
    await user.clear(sql);
    await user.type(sql, SQL);

    await user.click(screen.getByRole('button', { name: /test run/i }));
    await waitFor(() => expect(screen.getAllByTestId('spark')).toHaveLength(2));
    const second = calls.filter((c) => c.path === '/reports/preview')[1];
    expect((second.body as { report: { columns: unknown[] } }).report.columns).toEqual([trend]);
    // the learned columns came back and the sparkline column is still there
    expect(screen.getByTestId('series-column-2')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /create report/i }));
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.path === '/reports')).toBe(true));
    const saved = calls.find((c) => c.method === 'POST' && c.path === '/reports')!;
    const cols = (saved.body as { columns: { k: string }[] }).columns;
    expect(cols[cols.length - 1]).toEqual(trend);
    expect(cols[0]).toMatchObject({ k: 'warehouse', series: null });
  });

  it('refuses a sparkline query that does not filter on the keys', async () => {
    const calls = stubApi({ 'POST /reports/preview': () => ({ status: 200, json: previewResult }) });
    const user = userEvent.setup();
    renderAt('/reports/new');
    await user.type(screen.getByLabelText('Name'), 'Bad trend');
    await user.type(screen.getByLabelText('SQL'), 'SELECT warehouse, cases FROM ct_reporting.dv_assignment');
    await user.click(screen.getByRole('button', { name: /test run/i }));
    await screen.findByTestId('report-results');
    await user.click(screen.getByRole('button', { name: /add sparkline column/i }));
    const sql = screen.getByLabelText('Sparkline SQL');
    await user.clear(sql);
    await user.type(sql, 'SELECT 1 AS key, today() AS bucket, 1 AS value');
    await user.click(screen.getByRole('button', { name: /create report/i }));
    expect(await screen.findByText(/filter on \{keys:Array\(String\)\}/i)).toBeInTheDocument();
    expect(calls.some((c) => c.path === '/reports' && c.method === 'POST')).toBe(false);
  });
});


describe('ReportForm sparkline style', () => {
  it('a sparkline column can be drawn as bars, and the preview draws bars', async () => {
    const calls = stubApi({
      'POST /reports/preview': () => ({ status: 200, json: { ...previewResult,
        columns: [...previewResult.columns, { k: 'trend', label: 'Trend', format: 'spark', align: 'left' }],
        rows: [['01', 120, [1, 3, 2]], ['02', 75, [0, 4, 1]]] } }),
      'POST /reports': (body) => ({ status: 201, json: { ...(body as object), owner: null, created_at: null, updated_at: null } }),
      'GET /reports': () => ({ status: 200, json: [] }),
    });
    const user = userEvent.setup();
    renderAt('/reports/new');
    await user.type(screen.getByLabelText('Name'), 'Bars');
    await user.type(screen.getByLabelText('SQL'), 'SELECT warehouse, cases, [[1.0] AS trend FROM ct_reporting.dv_assignment');
    await user.click(screen.getByRole('button', { name: /test run/i }));
    await screen.findByTestId('report-results');
    await user.selectOptions(screen.getByLabelText('trend spark style'), 'bar');
    await waitFor(() => expect(screen.getAllByTestId('spark-bars')).toHaveLength(2));
    await user.click(screen.getByRole('button', { name: /create report/i }));
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.path === '/reports')).toBe(true));
    const cols = (calls.find((c) => c.method === 'POST' && c.path === '/reports')!.body as { columns: { k: string; spark_style: unknown }[] }).columns;
    expect(cols.find((c) => c.k === 'trend')!.spark_style).toBe('bar');
    expect(cols.find((c) => c.k === 'cases')!.spark_style).toBeNull();
  });
});
