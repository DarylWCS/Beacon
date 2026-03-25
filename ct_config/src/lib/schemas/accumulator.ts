import { z } from 'zod';
import { SOURCE_FIELD_REQUIRED_TYPES } from '../constants';

export const accumulatorSchema = z.object({
  id: z.string().min(1, 'ID is required').regex(/^[a-z][a-z0-9_]*$/, 'ID must be lowercase with underscores (e.g., total_deliveries)'),
  display_name: z.string().min(1, 'Display name is required').max(100),
  type: z.enum(['COUNT', 'SUM', 'AVG', 'MIN', 'MAX', 'LAST', 'RATE', 'DISTINCT']),
  source_field: z.string().optional().default(''),
  filter: z.string().optional().default(''),
  group_by: z.array(z.string().min(1)).optional().default([]),
}).refine(
  (data) => {
    if (SOURCE_FIELD_REQUIRED_TYPES.includes(data.type)) {
      return data.source_field && data.source_field.length > 0;
    }
    return true;
  },
  {
    message: 'Source field is required for this accumulator type',
    path: ['source_field'],
  },
);

export type AccumulatorFormValues = z.infer<typeof accumulatorSchema>;
