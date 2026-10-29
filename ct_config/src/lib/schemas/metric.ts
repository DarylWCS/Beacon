import { z } from 'zod';

/** `<op> <number>`, or blank: the same rule the API enforces (ct_api/app/metrics/thresholds.py). */
const THRESHOLD_RULE = /^(\s*(<=|>=|<|>|=)\s*-?\d+(\.\d+)?\s*)?$/;
const THRESHOLD_HINT = 'An operator and a number, e.g. < 95';

export const benchmarkSchema = z.object({
  name: z.string().min(1, 'Name is required'),
  value: z.coerce.number(),
  description: z.string().optional().default(''),
});

export const companyThresholdSchema = z
  .object({
    tenant_id: z.coerce.number(),
    company_code: z.string().min(1, 'Pick a company'),
    red: z.string().regex(THRESHOLD_RULE, THRESHOLD_HINT).optional().default(''),
    amber: z.string().regex(THRESHOLD_RULE, THRESHOLD_HINT).optional().default(''),
    green: z.string().regex(THRESHOLD_RULE, THRESHOLD_HINT).optional().default(''),
  })
  .refine((t) => !!(t.red?.trim() || t.amber?.trim() || t.green?.trim()), {
    message: 'Give at least one colour a rule, or remove the row',
    path: ['red'],
  });

export const metricSchema = z.object({
  id: z.string().min(1, 'ID is required').regex(/^[a-z][a-z0-9_]*$/, 'ID must be lowercase with underscores'),
  display_name: z.string().min(1, 'Display name is required').max(100),
  description: z.string().max(500).optional().default(''),
  formula: z.string().min(1, 'Formula is required'),
  unit: z.string().optional().default(''),
  thresholds_red: z.string().regex(THRESHOLD_RULE, THRESHOLD_HINT).optional().default(''),
  thresholds_amber: z.string().regex(THRESHOLD_RULE, THRESHOLD_HINT).optional().default(''),
  thresholds_green: z.string().regex(THRESHOLD_RULE, THRESHOLD_HINT).optional().default(''),
  compare_last_year: z.boolean().optional().default(false),
  owner: z.string().max(100).optional().default(''),
  standard_ref: z.string().max(20, 'At most 20 characters').regex(/^([A-Z]{1,4}-\d{3,4}(\/[A-Z]{1,4}-\d{3,4})*)?$/, 'Like M-073, or M-001/M-044').optional().default(''),
  tags: z.array(z.string()).optional().default([]),
  benchmarks: z.array(benchmarkSchema).optional().default([]),
  company_thresholds: z
    .array(companyThresholdSchema)
    .optional()
    .default([])
    .refine((rows) => new Set(rows.map((r) => r.company_code)).size === rows.length, {
      message: 'Each company can have only one row',
    }),
});

export type MetricFormValues = z.infer<typeof metricSchema>;
