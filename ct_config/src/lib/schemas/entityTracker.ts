import { z } from 'zod';

export const lifecycleEventSchema = z.object({
  name: z.string().min(1),
  event_type: z.string().min(1),
  timestamp_field: z.string().default('timestamp'),
});

export const timingMetricSchema = z.object({
  name: z.string().min(1),
  from_event: z.string().min(1),
  to_event: z.string().min(1),
  unit: z.string().default('hours'),
});

export const columnTypeEnum = z.enum(['string', 'integer', 'decimal', 'timestamp', 'boolean']);
export const operationEnum = z.enum(['set', 'set_first', 'increment', 'max', 'min']);
export const sourceKindEnum = z.enum(['literal', 'event_field', 'event_timestamp']);

export const columnRuleSourceSchema = z.object({
  kind: sourceKindEnum,
  field: z.string().nullable().optional(),
  value: z.unknown().optional(),
}).superRefine((src, ctx) => {
  if (src.kind === 'event_field' && (!src.field || src.field.trim() === '')) {
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: 'field is required when kind=event_field', path: ['field'] });
  }
  if (src.kind === 'literal' && (src.value === undefined || src.value === null || src.value === '')) {
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: 'value is required when kind=literal', path: ['value'] });
  }
});

export const columnRuleSchema = z.object({
  event_type: z.string().min(1, 'Event type is required'),
  op: operationEnum,
  source: columnRuleSourceSchema,
});

const COL_NAME_RE = /^[a-zA-Z_][a-zA-Z0-9_]*$/;

export const entityColumnSchema = z.object({
  name: z.string().min(1, 'Name is required').regex(COL_NAME_RE, 'Use letters, digits, underscores; cannot start with a digit'),
  type: columnTypeEnum,
  description: z.string().optional().default(''),
  rules: z.array(columnRuleSchema).default([]),
}).superRefine((col, ctx) => {
  const numeric = col.type === 'integer' || col.type === 'decimal';
  col.rules.forEach((rule, i) => {
    if (rule.op === 'increment' && !numeric) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: `op=increment requires column type integer or decimal (got ${col.type})`,
        path: ['rules', i, 'op'],
      });
    }
  });
});

export const entityTrackerSchema = z.object({
  name: z.string().min(1, 'Name is required').max(100),
  entity_type: z.string().min(1, 'Entity type is required'),
  key_fields: z.array(z.string().min(1, 'Path is required'))
    .min(1, 'At least one key field is required'),
  key_separator: z.string().min(1, 'Separator is required').default(':'),
  /** @deprecated kept for backwards-compat; do not surface in UI */
  key_field: z.string().optional().default(''),
  group_by: z.array(z.string()).optional().default([]),
  // Legacy fields kept in schema; the form does not surface them.
  lifecycle_events: z.array(lifecycleEventSchema).optional().default([]),
  timing_metrics: z.array(timingMetricSchema).optional().default([]),
  output_event_type: z.string().optional().default(''),
  columns: z.array(entityColumnSchema).optional().default([])
    .superRefine((cols, ctx) => {
      const seen = new Set<string>();
      cols.forEach((c, i) => {
        if (seen.has(c.name)) {
          ctx.addIssue({
            code: z.ZodIssueCode.custom,
            message: `column name '${c.name}' is duplicated`,
            path: [i, 'name'],
          });
        }
        seen.add(c.name);
      });
    }),
  active: z.boolean().optional().default(true),
  description: z.string().max(500).optional().default(''),
});

export type EntityTrackerFormValues = z.infer<typeof entityTrackerSchema>;
