import { z } from 'zod';

export const eventFieldSchema = z.object({
  name: z.string().min(1, 'Field name is required'),
  type: z.enum(['string', 'number', 'boolean', 'date']),
});

export const eventTypeSchema = z
  .object({
    name: z.string().min(1, 'Name is required').max(100),
    description: z.string().max(500).optional().default(''),
    fields: z.array(eventFieldSchema).min(1, 'At least one field is required'),
    enable_current_table: z.boolean().optional().default(false),
    current_entity_key: z.array(z.string()).optional().default([]),
    current_version_field: z.string().nullable().optional().default(null),
  })
  .superRefine((val, ctx) => {
    if (!val.enable_current_table) return;
    const fieldNames = new Set(val.fields.map((f) => f.name));
    if (val.current_entity_key.length === 0) {
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ['current_entity_key'],
        message: 'Select at least one entity-key field when the current-state table is enabled' });
    }
    for (const k of val.current_entity_key) {
      if (!fieldNames.has(k)) {
        ctx.addIssue({ code: z.ZodIssueCode.custom, path: ['current_entity_key'],
          message: `Entity-key field "${k}" is not a field of this event type` });
      }
    }
    if (val.current_version_field && !fieldNames.has(val.current_version_field)) {
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ['current_version_field'],
        message: `Version field "${val.current_version_field}" is not a field of this event type` });
    }
  });

export type EventTypeFormValues = z.infer<typeof eventTypeSchema>;
