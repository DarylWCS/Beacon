/**
 * Budget periods and the budget CSV, client side. The server is the authority (it
 * re-checks everything); these give instant feedback while typing and before upload.
 * Dates are 'YYYY-MM-DD' strings handled in UTC so no time zone can shift a day.
 * Same rules as ct_api/app/budgets/periods.py: weeks are ISO weeks starting Monday.
 */
import type { BudgetCreate, PeriodType } from '../types/budget';

export const PERIOD_TYPES: { value: PeriodType; label: string }[] = [
  { value: 'month', label: 'Month' },
  { value: 'week', label: 'Week (Mon-Sun)' },
  { value: 'day', label: 'Day' },
];

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

function toDate(s: string): Date | null {
  if (!ISO_DATE.test(s)) return null;
  const d = new Date(`${s}T00:00:00Z`);
  return Number.isNaN(d.getTime()) || d.toISOString().slice(0, 10) !== s ? null : d;
}

function fmt(d: Date): string {
  return d.toISOString().slice(0, 10);
}

export function isPeriodType(s: string): s is PeriodType {
  return s === 'day' || s === 'week' || s === 'month';
}

/** The first day of the period containing `date`. */
export function snapStart(type: PeriodType, date: string): string {
  const d = toDate(date);
  if (!d) return date;
  if (type === 'month') d.setUTCDate(1);
  if (type === 'week') d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7));
  return fmt(d);
}

export function daysIn(type: PeriodType, start: string): number {
  if (type === 'week') return 7;
  if (type === 'day') return 1;
  const d = toDate(start);
  if (!d) return 0;
  return new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 0)).getUTCDate();
}

/** The last day of the period (inclusive), for display. */
export function lastDay(type: PeriodType, start: string): string {
  const d = toDate(start);
  if (!d) return '';
  d.setUTCDate(d.getUTCDate() + daysIn(type, start) - 1);
  return fmt(d);
}

/** Why `date` cannot start a `type` period, naming the right date; null if it can. */
export function startProblem(type: PeriodType, date: string): string | null {
  if (!toDate(date)) return 'enter a date as YYYY-MM-DD';
  const right = snapStart(type, date);
  if (right === date) return null;
  return `${type === 'month' ? 'month budgets start on the 1st' : 'week budgets start on a Monday'}: did you mean ${right}?`;
}

export function periodLabel(type: PeriodType, start: string): string {
  const d = toDate(start);
  if (!d) return start;
  const my = `${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
  if (type === 'month') return my;
  return type === 'week' ? `w/c ${d.getUTCDate()} ${my}` : `${d.getUTCDate()} ${my}`;
}

/** Roughly value / days, for display while typing; the server computes the exact figure. */
export function perDay(value: string, type: PeriodType, start: string): string {
  const n = daysIn(type, start);
  const v = Number(value);
  if (!n || !Number.isFinite(v)) return '';
  return (Math.trunc((v / n) * 10_000) / 10_000).toLocaleString(undefined, { maximumFractionDigits: 4 });
}

/** The value as it should be sent: a plain decimal with at most 4 places, or an error. */
export function valueProblem(value: string): string | null {
  const v = value.trim();
  if (!/^\d+(\.\d+)?$/.test(v)) return 'enter a number of zero or more, e.g. 2500 or 1250.5';
  const places = v.includes('.') ? v.split('.')[1].replace(/0+$/, '').length : 0;
  if (places > 4) return 'at most 4 decimal places';
  if (Number(v) >= 1e14) return 'must be below 100,000,000,000,000';
  return null;
}

// ------------------------------------------------------------------ CSV

export const CSV_COLUMNS = [
  'company_code', 'facility_code', 'warehouse_code', 'section_code', 'activity_code',
  'period_type', 'period_start', 'budget_value', 'notes',
] as const;
const REQUIRED = CSV_COLUMNS.filter((c) => c !== 'notes' && c !== 'section_code');

/** RFC 4180-ish: quoted fields, doubled quotes, CRLF or LF. */
export function parseCsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let field = '';
  let quoted = false;
  const src = text.replace(/^\uFEFF/, '');
  for (let i = 0; i < src.length; i++) {
    const c = src[i];
    if (quoted) {
      if (c === '"' && src[i + 1] === '"') { field += '"'; i++; }
      else if (c === '"') quoted = false;
      else field += c;
    } else if (c === '"') quoted = true;
    else if (c === ',') { row.push(field); field = ''; }
    else if (c === '\n' || c === '\r') {
      if (c === '\r' && src[i + 1] === '\n') i++;
      row.push(field); field = '';
      if (row.some((f) => f.trim() !== '')) rows.push(row);
      row = [];
    } else field += c;
  }
  row.push(field);
  if (row.some((f) => f.trim() !== '')) rows.push(row);
  return rows;
}

export interface ParsedUpload {
  rows: BudgetCreate[];
  /** File-level problem (bad header) or per-row problems; row numbers count data rows from 1. */
  problems: { row: number | null; message: string }[];
}

export function rowsFromCsv(text: string): ParsedUpload {
  const table = parseCsv(text);
  if (table.length === 0) return { rows: [], problems: [{ row: null, message: 'the file is empty' }] };
  const header = table[0].map((h) => h.trim().toLowerCase());
  const missing = REQUIRED.filter((c) => !header.includes(c));
  const unknown = header.filter((h) => !(CSV_COLUMNS as readonly string[]).includes(h));
  if (missing.length || unknown.length) {
    const parts = [];
    if (missing.length) parts.push(`missing column(s): ${missing.join(', ')}`);
    if (unknown.length) parts.push(`unknown column(s): ${unknown.join(', ')}`);
    return { rows: [], problems: [{ row: null, message: `${parts.join('; ')}. Use the template.` }] };
  }
  const at = (cells: string[], col: string) => (cells[header.indexOf(col)] ?? '').trim();
  const rows: BudgetCreate[] = [];
  const problems: ParsedUpload['problems'] = [];
  table.slice(1).forEach((cells, i) => {
    const n = i + 1;
    const type = at(cells, 'period_type').toLowerCase();
    const start = at(cells, 'period_start');
    const value = at(cells, 'budget_value').replace(/[\s,]/g, '');
    for (const col of REQUIRED) {
      if (!at(cells, col)) problems.push({ row: n, message: `${col} is empty` });
    }
    if (type && !isPeriodType(type)) problems.push({ row: n, message: `period_type must be day, week or month, not "${type}"` });
    else if (type && start) {
      const p = startProblem(type as PeriodType, start);
      if (p) problems.push({ row: n, message: p });
    }
    if (value) {
      const p = valueProblem(value);
      if (p) problems.push({ row: n, message: `budget_value: ${p}` });
    }
    rows.push({
      company_code: at(cells, 'company_code'),
      facility_code: at(cells, 'facility_code'),
      warehouse_code: at(cells, 'warehouse_code'),
      section_code: at(cells, 'section_code'),
      activity_code: at(cells, 'activity_code'),
      period_type: (isPeriodType(type) ? type : 'month') as PeriodType,
      period_start: start,
      budget_value: value,
      notes: at(cells, 'notes') || null,
    });
  });
  if (rows.length === 0) problems.push({ row: null, message: 'the file has a header but no rows' });
  return { rows, problems };
}
