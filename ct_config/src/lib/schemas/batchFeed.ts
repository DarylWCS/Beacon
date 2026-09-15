import { z } from 'zod';

export const batchFeedColumnSchema = z.object({
  source_column: z.string().min(1, 'Source column is required'),
  source_type: z.string().nullable().optional().default(null),
  target_column: z.string().min(1, 'Target column is required'),
  target_type: z.string().min(1, 'Target type is required'),
  transform: z.string().nullable().optional().default(null),
  nullable: z.boolean().default(true),
  is_primary_key: z.boolean().default(false),
});

export const batchFeedSchema = z
  .object({
    name: z.string().min(1, 'Name is required').max(100),
    description: z.string().optional().default(''),
    source_type: z.string().min(1, 'Source type is required'),
    source_connection_id: z.string().min(1, 'Source connection is required'),
    source_schema: z.string().min(1, 'Source schema is required'),
    source_table: z.string().min(1, 'Source table is required'),
    source_where: z.string().optional().default(''),

    // Destination
    destination_type: z.enum(['postgres', 'snowflake', 'clickhouse']).default('postgres'),
    target_connection_id: z.string().min(1, 'Target connection is required'),
    target_schema: z.string().min(1, 'Target schema is required'),
    target_table: z.string().min(1, 'Target table is required'),
    snowflake_database: z.string().optional().default(''),
    snowflake_warehouse: z.string().optional().default(''),
    clickhouse_database: z.string().optional().default(''),

    // Load
    load_mode: z.enum(['full_refresh', 'incremental', 'snapshot_append', 'cdc']),
    watermark_column: z.string().optional().default(''),
    snapshot_date_column: z.string().optional().default('snapshot_date'),
    // Required for every mode except cdc (enforced in superRefine).
    schedule_cron: z.string().optional().default(''),
    enabled: z.boolean().default(true),
    batch_size: z.coerce.number().int().positive().default(5000),
    auto_create_target: z.boolean().default(true),
    // cdc only
    keep_history: z.boolean().default(true),
    retention_months: z.preprocess(
      (v) => (v === '' || v === null || v === undefined ? null : Number(v)),
      z.number().int().positive('Retention must be a whole number of months').nullable(),
    ),
    columns: z.array(batchFeedColumnSchema).min(1, 'At least one column mapping is required'),
  })
  .superRefine((data, ctx) => {
    if (data.load_mode !== 'cdc' && !data.schedule_cron) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['schedule_cron'],
        message: 'Schedule is required',
      });
    }
    if (data.load_mode === 'cdc' && data.destination_type !== 'clickhouse') {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['load_mode'],
        message: 'CDC replication requires ClickHouse as the destination',
      });
    }
    if (data.load_mode === 'cdc' && !data.columns.some((c) => c.is_primary_key)) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['columns'],
        message: 'Mark the primary key column(s) — they become the sorting key of the current-state table',
      });
    }
    if (data.load_mode === 'incremental' && !data.watermark_column) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['watermark_column'],
        message: 'Watermark column is required for incremental load',
      });
    }
    if (data.load_mode === 'incremental' && !data.columns.some((c) => c.is_primary_key)) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['columns'],
        message: 'Mark at least one column as primary key for incremental upsert',
      });
    }
    if (
      data.load_mode === 'incremental' &&
      data.watermark_column &&
      !data.columns.some((c) => c.target_column === data.watermark_column)
    ) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['watermark_column'],
        message: 'Watermark column must match one of the mapped target columns below',
      });
    }
    if (data.load_mode === 'snapshot_append' && data.destination_type !== 'snowflake' && data.destination_type !== 'clickhouse') {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['load_mode'],
        message: 'Snapshot append requires Snowflake or ClickHouse as the destination',
      });
    }
    if (data.load_mode === 'snapshot_append' && !data.snapshot_date_column) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['snapshot_date_column'],
        message: 'Snapshot date column name is required',
      });
    }
  });

export type BatchFeedFormValues = z.infer<typeof batchFeedSchema>;
