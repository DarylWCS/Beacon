import { z } from 'zod';

export const fieldMappingSchema = z.object({
  source_column: z.string().min(1, 'Source column is required'),
  target_field: z.string().min(1, 'Target field is required'),
  transform: z.string().nullable().optional().default(null),
});

export const computedFieldSchema = z.object({
  target_field: z.string().min(1, 'Target field is required'),
  expression: z.string().min(1, 'Expression is required'),
});

export const lookupJoinColumnSchema = z.object({
  source_column: z.string().min(1, 'Source column is required'),
  lookup_column: z.string().min(1, 'Lookup column is required'),
});

export const lookupFieldMappingSchema = z.object({
  lookup_column: z.string().min(1, 'Lookup column is required'),
  target_field: z.string().min(1, 'Target field is required'),
  transform: z.string().nullable().optional().default(null),
});

export const eventLookupSchema = z.object({
  lookup_schema: z.string().min(1, 'Schema is required'),
  lookup_table: z.string().min(1, 'Table is required'),
  join_columns: z.array(lookupJoinColumnSchema).min(1, 'At least one join column is required'),
  field_mappings: z.array(lookupFieldMappingSchema).min(1, 'At least one field mapping is required'),
});

export const cdcMappingSchema = z.object({
  name: z.string().min(1, 'Name is required').max(100),
  source_table: z.string().min(1, 'Source table is required'),
  source_schema: z.string().min(1, 'Source schema is required'),
  operations: z.array(z.enum(['INSERT', 'UPDATE', 'DELETE'])).min(1, 'Select at least one operation'),
  event_type: z.string().min(1, 'Event type is required'),
  field_mappings: z.array(fieldMappingSchema).min(1, 'At least one field mapping is required'),
  computed_fields: z.array(computedFieldSchema).optional().default([]),
  lookups: z.array(eventLookupSchema).optional().default([]),
  change_columns: z.array(z.string().min(1)).optional().default([]),
  row_filter: z.string().optional().default(''),
  trigger_field: z.string().optional().default(''),
  trigger_from: z.string().optional().default(''),
  trigger_to: z.string().optional().default(''),
  active: z.boolean().optional().default(true),
  description: z.string().max(500).optional().default(''),
});

export type CDCMappingFormValues = z.infer<typeof cdcMappingSchema>;
