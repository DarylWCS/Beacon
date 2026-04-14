import { z } from 'zod';

const eventSourceSchema = z.object({
  event_type: z.string().min(1, 'Event type is required'),
  field: z.string().min(1, 'Field is required'),
});

export const accumulatorSchema = z.object({
  id: z.string().min(1, 'ID is required').regex(/^[a-z][a-z0-9_]*$/, 'ID must be lowercase with underscores (e.g., total_deliveries)'),
  display_name: z.string().min(1, 'Display name is required').max(100),
  type: z.enum(['COUNT', 'SUM', 'AVG', 'MIN', 'MAX', 'LAST', 'RATE', 'DISTINCT']),
  event_sources: z.array(eventSourceSchema).optional().default([]),
  filter: z.string().optional().default(''),
  group_by: z.array(z.string().min(1)).optional().default([]),
});

export type AccumulatorFormValues = z.infer<typeof accumulatorSchema>;
