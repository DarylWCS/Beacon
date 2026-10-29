import { z } from 'zod';
import type { Accumulator, AccumulatorCreate } from '../../types/accumulator';

/** Column names a breakdown may not take: every measure view uses them itself. */
export const RESERVED_COLUMNS = new Set([
  'bucket', 'bucket_date', 'warehouse_key', 'total', 'n', 'lo', 'hi',
  'distinct_key', 'last_value', 'last_at', 'tenant_id', '_boundary',
]);

export const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '');

const eventSourceSchema = z.object({
  event_type: z.string().min(1, 'Choose an event type'),
  field: z.string(),
});

const breakdownSchema = z.object({
  field: z.string().min(1, 'Choose a column'),
  as: z.string().regex(/^([a-z][a-z0-9_]*)?$/, 'Lowercase letters, digits and underscores'),
});

/**
 * The measure form. `source` is one control: "view:<name>" for a replica view, or
 * "event" for event types (then event_sources lists them). The same rules as the API
 * (ct_api/app/schemas/accumulator.py), so most mistakes show before the round trip.
 */
export const accumulatorSchema = z.object({
  id: z.string().regex(/^[a-z][a-z0-9_]{0,59}$/, 'Lowercase letters, digits and underscores, starting with a letter'),
  display_name: z.string().min(1, 'Name is required').max(100).refine((v) => !/[[\]]/.test(v), 'Cannot contain [ or ]'),
  type: z.enum(['COUNT', 'SUM', 'AVG', 'MIN', 'MAX', 'LAST', 'DISTINCT']),
  source: z.string().min(1, 'Choose a source'),
  event_sources: z.array(eventSourceSchema),
  value_column: z.string(),
  time_column: z.string(),
  detail_level: z.enum(['1m', '15m', '1h', '1d']),
  is_snapshot: z.boolean(),
  filter: z.string(),
  group_by: z.array(breakdownSchema),
  preaggregate: z.enum(['auto', 'on', 'off']),
  refresh_minutes: z.string().regex(/^(\d{0,4})$/, 'Minutes, 1 to 1440'),
  owner: z.string().max(100),
  definition: z.string(),
  standard_ref: z.string().max(20, 'At most 20 characters').regex(/^([A-Z]{1,4}-\d{3,4}(\/[A-Z]{1,4}-\d{3,4})*)?$/, 'Like M-073, or M-001/M-044'),
}).superRefine((v, ctx) => {
  const isEvent = v.source === 'event';
  if (isEvent) {
    if (v.event_sources.length === 0) {
      ctx.addIssue({ code: 'custom', path: ['event_sources'], message: 'Add at least one event type' });
    }
    if (v.type !== 'COUNT') {
      v.event_sources.forEach((s, i) => {
        if (!s.field) ctx.addIssue({ code: 'custom', path: ['event_sources', i, 'field'], message: `${v.type} needs a field` });
      });
    }
  } else {
    if (v.type !== 'COUNT' && !v.value_column) {
      ctx.addIssue({ code: 'custom', path: ['value_column'], message: `${v.type} needs a column` });
    }
    if (!v.time_column) ctx.addIssue({ code: 'custom', path: ['time_column'], message: 'Choose a date column' });
    if (v.detail_level === '1m') {
      ctx.addIssue({ code: 'custom', path: ['detail_level'], message: '1 minute is for event sources only' });
    }
  }
  const seen = new Set<string>();
  v.group_by.forEach((b, i) => {
    const name = b.as || slug(b.field);
    if (RESERVED_COLUMNS.has(name)) {
      ctx.addIssue({ code: 'custom', path: ['group_by', i, 'as'], message: `"${name}" is reserved; give it another name` });
    }
    if (seen.has(name)) ctx.addIssue({ code: 'custom', path: ['group_by', i, 'as'], message: `Two breakdowns are called "${name}"` });
    seen.add(name);
  });
  const r = v.refresh_minutes ? Number(v.refresh_minutes) : null;
  if (r !== null && (r < 1 || r > 1440)) {
    ctx.addIssue({ code: 'custom', path: ['refresh_minutes'], message: 'Minutes, 1 to 1440' });
  }
});

export type AccumulatorFormValues = z.infer<typeof accumulatorSchema>;

export const EMPTY_MEASURE: AccumulatorFormValues = {
  id: '', display_name: '', type: 'SUM', source: '', event_sources: [], value_column: '',
  time_column: '', detail_level: '1h', is_snapshot: false, filter: '', group_by: [],
  preaggregate: 'auto', refresh_minutes: '', owner: '', definition: '', standard_ref: '',
};

export function toFormValues(a: Accumulator): AccumulatorFormValues {
  return {
    id: a.id,
    display_name: a.display_name,
    type: a.type,
    source: a.source_kind === 'view' ? `view:${a.source_view ?? ''}` : 'event',
    // Event fields may be stored as display names ("Pick Qty"); the API slugs them, and
    // the form's column lists use the ClickHouse names, so show the slugged form.
    event_sources: a.event_sources.map((s) => ({ event_type: s.event_type, field: s.field ? slug(s.field) : '' })),
    value_column: a.value_column ?? '',
    time_column: a.source_kind === 'view' ? a.time_column : '',
    detail_level: a.detail_level,
    is_snapshot: a.is_snapshot,
    filter: a.filter ?? '',
    group_by: a.group_by.map((b) => ({
      field: a.source_kind === 'event' ? slug(b.field) : b.field,
      as: b.as && b.as !== slug(b.field) ? b.as : '',
    })),
    preaggregate: a.preaggregate === null ? 'auto' : a.preaggregate ? 'on' : 'off',
    refresh_minutes: a.refresh_minutes ? String(a.refresh_minutes) : '',
    owner: a.owner ?? '',
    definition: a.definition ?? '',
    standard_ref: a.standard_ref ?? '',
  };
}

export function toPayload(v: AccumulatorFormValues): AccumulatorCreate {
  const isEvent = v.source === 'event';
  return {
    id: v.id,
    display_name: v.display_name.trim(),
    type: v.type,
    source_kind: isEvent ? 'event' : 'view',
    event_sources: isEvent ? v.event_sources.map((s) => ({ event_type: s.event_type, field: v.type === 'COUNT' ? '' : s.field })) : [],
    source_view: isEvent ? null : v.source.slice(5),
    value_column: isEvent || v.type === 'COUNT' ? null : v.value_column || null,
    time_column: isEvent ? 'timestamp' : v.time_column,
    detail_level: v.detail_level,
    is_snapshot: v.is_snapshot,
    filter: v.filter.trim(),
    group_by: v.group_by.map((b) => ({ field: b.field, as: b.as || null })),
    preaggregate: v.preaggregate === 'auto' ? null : v.preaggregate === 'on',
    refresh_minutes: v.refresh_minutes ? Number(v.refresh_minutes) : null,
    owner: v.owner.trim() || null,
    definition: v.definition.trim() || null,
    standard_ref: v.standard_ref.trim() || null,
  };
}
