import { z } from 'zod';

export const fieldMappingSchema = z.object({
  source_column: z.string().min(1, 'Source column is required'),
  target_field: z.string().min(1, 'Target field is required'),
  transform: z.string().nullable().optional().default(null),
});

export const cdcMappingSchema = z.object({
  name: z.string().min(1, 'Name is required').max(100),
  source_table: z.string().min(1, 'Source table is required'),
  source_schema: z.string().min(1, 'Source schema is required'),
  operations: z.array(z.enum(['INSERT', 'UPDATE', 'DELETE'])).min(1, 'Select at least one operation'),
  event_type: z.string().min(1, 'Event type is required'),
  field_mappings: z.array(fieldMappingSchema).min(1, 'At least one field mapping is required'),
  active: z.boolean().optional().default(true),
  description: z.string().max(500).optional().default(''),
});

export type CDCMappingFormValues = z.infer<typeof cdcMappingSchema>;
