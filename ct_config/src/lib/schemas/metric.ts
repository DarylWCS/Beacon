import { z } from 'zod';

export const benchmarkSchema = z.object({
  name: z.string().min(1, 'Name is required'),
  value: z.coerce.number(),
  description: z.string().optional().default(''),
});

export const metricSchema = z.object({
  id: z.string().min(1, 'ID is required').regex(/^[a-z][a-z0-9_]*$/, 'ID must be lowercase with underscores'),
  display_name: z.string().min(1, 'Display name is required').max(100),
  description: z.string().max(500).optional().default(''),
  formula: z.string().min(1, 'Formula is required'),
  unit: z.string().optional().default(''),
  thresholds_red: z.string().optional().default(''),
  thresholds_amber: z.string().optional().default(''),
  thresholds_green: z.string().optional().default(''),
  tags: z.array(z.string()).optional().default([]),
  benchmarks: z.array(benchmarkSchema).optional().default([]),
});

export type MetricFormValues = z.infer<typeof metricSchema>;
