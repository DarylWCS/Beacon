import { z } from 'zod';
import type {
  Report,
  ReportBase,
  ReportColumn,
  ReportParam,
  ReportParamType,
} from '../../types/report';

/** The presets a date_range default can name (ct_api/app/reports/engine.py). */
export const DATE_RANGE_PRESETS: { value: string; label: string }[] = [
  { value: 'today', label: 'Today' },
  { value: 'yesterday', label: 'Yesterday' },
  { value: 'last_7_days', label: 'Last 7 days' },
  { value: 'last_30_days', label: 'Last 30 days' },
  { value: 'this_week', label: 'This week' },
  { value: 'last_week', label: 'Last week' },
  { value: 'this_month', label: 'This month' },
  { value: 'last_month', label: 'Last month' },
];

export const PARAM_TYPES: { value: ReportParamType; label: string }[] = [
  { value: 'text', label: 'Text' },
  { value: 'number', label: 'Number' },
  { value: 'date', label: 'Date' },
  { value: 'date_range', label: 'Date range' },
  { value: 'select', label: 'Select' },
];

export const COLUMN_FORMATS = ['text', 'integer', 'decimal', 'percent', 'date', 'datetime', 'spark'] as const;
export const SERIES_BUCKETS = ['day', 'week', 'month'] as const;
export const MAX_SERIES_COLUMNS = 3;

/** The starting query for a new sparkline column; the author replaces the source. */
export const SERIES_SQL_TEMPLATE = `SELECT <key column> AS key,
       toStartOfWeek(<date column>, 1) AS bucket,
       sum(<number column>) AS value
FROM ct_reporting.<view>
WHERE <key column> IN {keys:Array(String)}
  AND <date column> >= {from:Date} AND <date column> < {to:Date}
GROUP BY key, bucket`;

/** A report id suggested from its name, within the API's ^[a-z][a-z0-9_]{0,99}$. */
export function reportSlug(name: string): string {
  const s = name.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '');
  return (/^[a-z]/.test(s) ? s : s ? `r_${s}` : '').slice(0, 100);
}

const DATE = /^\d{4}-\d{2}-\d{2}$/;

export const reportParamFormSchema = z.object({
  name: z.string().regex(/^[a-z][a-z0-9_]{0,40}$/, 'Lowercase, digits and underscores, starting with a letter'),
  label: z.string().min(1, 'Label is required'),
  type: z.enum(['text', 'number', 'date', 'date_range', 'select']),
  required: z.boolean(),
  column: z.string(),
  /** The default for text / number / date / select. */
  default_value: z.string(),
  /** date_range: '' (none), a preset name, or 'custom' (from/to below). */
  default_preset: z.string(),
  default_from: z.string(),
  default_to: z.string(),
  /** select: where the choices come from. */
  options_source: z.enum(['column', 'fixed', 'sql']),
  options_text: z.string(),
  options_sql: z.string(),
  help: z.string(),
}).superRefine((p, ctx) => {
  if (p.type === 'number' && p.default_value.trim() !== '' && Number.isNaN(Number(p.default_value))) {
    ctx.addIssue({ code: 'custom', path: ['default_value'], message: 'Not a number' });
  }
  if (p.type === 'date' && p.default_value !== '' && !DATE.test(p.default_value)) {
    ctx.addIssue({ code: 'custom', path: ['default_value'], message: 'YYYY-MM-DD' });
  }
  if (p.type === 'date_range' && p.default_preset === 'custom') {
    if (!DATE.test(p.default_from)) ctx.addIssue({ code: 'custom', path: ['default_from'], message: 'From date required' });
    if (!DATE.test(p.default_to)) ctx.addIssue({ code: 'custom', path: ['default_to'], message: 'To date required' });
  }
  if (p.type === 'select' && p.options_source === 'fixed' && splitOptions(p.options_text).length === 0) {
    ctx.addIssue({ code: 'custom', path: ['options_text'], message: 'List at least one option' });
  }
  if (p.type === 'select' && p.options_source === 'sql' && !p.options_sql.trim()) {
    ctx.addIssue({ code: 'custom', path: ['options_sql'], message: 'Options SQL is required' });
  }
  if (!p.column.trim() && !p.required && paramDefault(p) === null) {
    ctx.addIssue({
      code: 'custom',
      path: ['required'],
      message: 'Used in the SQL as a placeholder, so it must be required or have a default',
    });
  }
});

export const seriesSchema = z.object({
  key: z.string().min(1, 'Choose the column whose value is the key'),
  bucket: z.enum(SERIES_BUCKETS),
  points: z.coerce.number().int('Whole number').min(2, 'At least 2').max(60, 'At most 60'),
  sql: z.string().min(1, 'The sparkline query is required')
    .refine((s) => s.includes('{keys:'), 'Filter on {keys:Array(String)} so it reads only the rows shown'),
});

export const reportColumnSchema = z.object({
  k: z.string().regex(/^[A-Za-z_][A-Za-z0-9_]*$/, 'Letters, digits and underscores'),
  label: z.string().min(1, 'Label is required'),
  format: z.enum(COLUMN_FORMATS),
  align: z.enum(['left', 'right']),
  series: seriesSchema.nullable().optional(),
  spark_style: z.enum(['line', 'bar']).nullable().optional(),
});

export const reportSchema = z.object({
  id: z.string().regex(/^[a-z][a-z0-9_]{0,99}$/, 'Lowercase, digits and underscores, starting with a letter'),
  name: z.string().min(1, 'Name is required').max(160),
  category: z.string(),
  description: z.string(),
  visibility: z.enum(['system', 'shared', 'private']),
  row_limit: z.coerce.number().int('Whole number').min(1, 'At least 1').max(1000, 'At most 1000'),
  sql: z.string().min(1, 'SQL is required'),
  params: z.array(reportParamFormSchema).superRefine((params, ctx) => {
    const seen = new Set<string>();
    params.forEach((p, i) => {
      if (seen.has(p.name)) ctx.addIssue({ code: 'custom', path: [i, 'name'], message: 'Duplicate name' });
      seen.add(p.name);
    });
  }),
  columns: z.array(reportColumnSchema).superRefine((cols, ctx) => {
    const seen = new Set<string>();
    cols.forEach((c, i) => {
      if (seen.has(c.k)) ctx.addIssue({ code: 'custom', path: [i, 'k'], message: 'Duplicate column key' });
      seen.add(c.k);
    });
    if (cols.filter((c) => c.series).length > MAX_SERIES_COLUMNS) {
      ctx.addIssue({ code: 'custom', message: `At most ${MAX_SERIES_COLUMNS} sparkline columns` });
    }
  }),
  sort_column: z.string(),
  sort_dir: z.enum(['asc', 'desc']),
});

export type ReportParamFormValues = z.infer<typeof reportParamFormSchema>;
export type ReportFormValues = z.infer<typeof reportSchema>;

export function splitOptions(text: string): string[] {
  return text.split(',').map((s) => s.trim()).filter(Boolean);
}

export function emptyParam(): ReportParamFormValues {
  return {
    name: '', label: '', type: 'text', required: false, column: '',
    default_value: '', default_preset: '', default_from: '', default_to: '',
    options_source: 'column', options_text: '', options_sql: '', help: '',
  };
}

export const EMPTY_REPORT_FORM: ReportFormValues = {
  id: '', name: '', category: 'General', description: '', visibility: 'shared', row_limit: 500,
  sql: '', params: [], columns: [], sort_column: '', sort_dir: 'asc',
};

/** A criterion's default in the API's shape, or null for none. */
export function paramDefault(p: ReportParamFormValues): unknown {
  switch (p.type) {
    case 'date_range':
      if (p.default_preset === 'custom') return { from: p.default_from, to: p.default_to };
      return p.default_preset || null;
    case 'number':
      return p.default_value.trim() === '' ? null : Number(p.default_value);
    default:
      return p.default_value === '' ? null : p.default_value;
  }
}

function paramToForm(p: ReportParam): ReportParamFormValues {
  const f = { ...emptyParam(), name: p.name, label: p.label, type: p.type, required: p.required,
    column: p.column ?? '', help: p.help ?? '' };
  if (p.type === 'date_range') {
    if (p.default && typeof p.default === 'object') {
      f.default_preset = 'custom';
      f.default_from = p.default.from ?? '';
      f.default_to = p.default.to ?? '';
    } else {
      f.default_preset = p.default ? String(p.default) : '';
    }
  } else {
    f.default_value = p.default === null || p.default === undefined ? '' : String(p.default);
  }
  if (p.options_sql) {
    f.options_source = 'sql';
    f.options_sql = p.options_sql;
  } else if (p.options && p.options.length) {
    f.options_source = 'fixed';
    f.options_text = p.options.join(', ');
  }
  return f;
}

function paramFromForm(p: ReportParamFormValues): ReportParam {
  const isSelect = p.type === 'select';
  return {
    name: p.name,
    label: p.label,
    type: p.type,
    required: p.required,
    default: paramDefault(p),
    column: p.column.trim() || null,
    options: isSelect && p.options_source === 'fixed' ? splitOptions(p.options_text) : null,
    options_sql: isSelect && p.options_source === 'sql' ? p.options_sql.trim() : null,
    help: p.help.trim() || null,
  };
}

export function reportToForm(r: Report): ReportFormValues {
  return {
    id: r.id,
    name: r.name,
    category: r.category,
    description: r.description,
    visibility: r.visibility,
    row_limit: r.row_limit,
    sql: r.sql,
    params: r.params.map(paramToForm),
    columns: r.columns.map((c) => ({ ...c })),
    sort_column: r.default_sort?.column ?? '',
    sort_dir: r.default_sort?.dir ?? 'asc',
  };
}

/** The form as the API's ReportBase (create adds `id`). */
export function reportFromForm(v: ReportFormValues): ReportBase {
  return {
    name: v.name,
    description: v.description,
    category: v.category.trim() || 'General',
    sql: v.sql,
    params: v.params.map(paramFromForm),
    // spark_style only means something on a sparkline; elsewhere it is dropped.
    columns: v.columns.map((c) => (c.series
      ? { ...c, format: 'spark' as const, spark_style: c.spark_style || 'line', series: { ...c.series, points: Number(c.series.points) } }
      : { ...c, series: null, spark_style: c.format === 'spark' ? c.spark_style || 'line' : null })),
    default_sort: v.sort_column ? { column: v.sort_column, dir: v.sort_dir } : null,
    row_limit: Number(v.row_limit),
    visibility: v.visibility,
  };
}

/** The criteria defaults as run params ({name: value}), skipping those without one. */
export function defaultParams(params: ReportParamFormValues[]): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const p of params) {
    const d = paramDefault(p);
    if (d !== null && p.name) out[p.name] = d;
  }
  return out;
}

/** Columns the server returned, keeping the label/format/align already set for a key. */
export function mergeColumns(current: ReportColumn[], learned: ReportColumn[]): ReportColumn[] {
  const byKey = new Map(current.map((c) => [c.k, c]));
  const merged = learned.map((c) => byKey.get(c.k) ?? c);
  // A sparkline column is never learned from the SQL: keep the ones being edited.
  const have = new Set(merged.map((c) => c.k));
  return [...merged, ...current.filter((c) => c.series && !have.has(c.k))];
}

/** A new sparkline column keyed on `key`, with a starting query to edit. */
export function newSeriesColumn(existing: string[], key: string): ReportColumn {
  let k = 'trend';
  for (let i = 2; existing.includes(k); i++) k = `trend_${i}`;
  return { k, label: 'Trend', format: 'spark', align: 'left', spark_style: 'line',
    series: { key, bucket: 'week', points: 12, sql: SERIES_SQL_TEMPLATE } };
}
