import { z } from 'zod';

export const lifecycleEventSchema = z.object({
  name: z.string().min(1, 'Name is required'),
  event_type: z.string().min(1, 'Event type is required'),
  timestamp_field: z.string().min(1).default('timestamp'),
});

export const timingMetricSchema = z.object({
  name: z.string().min(1, 'Name is required'),
  from_event: z.string().min(1, 'From event is required'),
  to_event: z.string().min(1, 'To event is required'),
  unit: z.string().min(1).default('hours'),
});

export const entityTrackerSchema = z.object({
  name: z.string().min(1, 'Name is required').max(100),
  entity_type: z.string().min(1, 'Entity type is required'),
  key_field: z.string().min(1, 'Key field is required'),
  group_by: z.array(z.string().min(1)).optional().default([]),
  lifecycle_events: z.array(lifecycleEventSchema).min(1, 'At least one lifecycle event is required'),
  timing_metrics: z.array(timingMetricSchema).optional().default([]),
  output_event_type: z.string().min(1, 'Output event type is required'),
  active: z.boolean().optional().default(true),
  description: z.string().max(500).optional().default(''),
});

export type EntityTrackerFormValues = z.infer<typeof entityTrackerSchema>;
