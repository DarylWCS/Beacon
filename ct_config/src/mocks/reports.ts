import type { Report, ReportRunResponse } from '../types/report';

/** Report fixtures for tests: shaped like GET /api/v1/reports. */
export const seedReports: Report[] = [
  {
    id: 'assignments_by_ship_date',
    name: 'Assignments by ship date',
    description: 'Pick assignments for a ship date range.',
    category: 'Operations',
    sql: 'SELECT warehouse_code AS warehouse, ship_date, case_qty AS cases\nFROM ct_reporting.dv_assignment',
    params: [
      { name: 'ship_date', label: 'Ship date', type: 'date_range', required: true, default: 'last_7_days',
        column: 'ship_date', options: null, options_sql: null, help: null },
      { name: 'warehouse', label: 'Warehouse', type: 'select', required: false, default: null,
        column: 'warehouse', options: null, options_sql: null, help: null },
    ],
    columns: [
      { k: 'warehouse', label: 'Warehouse', format: 'text', align: 'left' },
      { k: 'ship_date', label: 'Ship date', format: 'date', align: 'left' },
      { k: 'cases', label: 'Cases', format: 'integer', align: 'right' },
    ],
    default_sort: { column: 'ship_date', dir: 'asc' },
    row_limit: 500,
    visibility: 'system',
    owner: null,
    created_at: '2026-10-10T11:42:42Z',
    updated_at: '2026-10-10T11:42:49Z',
  },
  {
    id: 'cycle_count_variances',
    name: 'Cycle count variances',
    description: 'Counts that differed from the system.',
    category: 'Inventory',
    sql: 'SELECT warehouse_code AS warehouse, variance_qty FROM ct_reporting.dv_cycle_count',
    params: [
      { name: 'item', label: 'Item', type: 'text', required: false, default: null,
        column: 'item', options: null, options_sql: null, help: null },
    ],
    columns: [],
    default_sort: null,
    row_limit: 200,
    visibility: 'private',
    owner: 'daryl',
    created_at: null,
    updated_at: null,
  },
];

export const previewResult: ReportRunResponse = {
  columns: [
    { k: 'warehouse', label: 'Warehouse', format: 'text', align: 'left' },
    { k: 'cases', label: 'Cases', format: 'integer', align: 'right' },
  ],
  rows: [['01', 120], ['02', 75]],
  offset: 0,
  limit: 50,
  has_more: true,
  elapsed_ms: 42,
  applied: {},
};
