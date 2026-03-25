import { z } from 'zod';

export const eventFieldSchema = z.object({
  name: z.string().min(1, 'Field name is required'),
  type: z.enum(['string', 'number', 'boolean', 'date']),
});

export const eventTypeSchema = z.object({
  name: z.string().min(1, 'Name is required').max(100),
  description: z.string().max(500).optional().default(''),
  fields: z.array(eventFieldSchema).min(1, 'At least one field is required'),
});

export type EventTypeFormValues = z.infer<typeof eventTypeSchema>;
