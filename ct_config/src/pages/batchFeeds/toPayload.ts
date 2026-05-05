import type { BatchFeedFormValues } from '../../lib/schemas/batchFeed';
import type { BatchFeedCreate } from '../../types/batchFeed';

export function formToCreatePayload(data: BatchFeedFormValues): BatchFeedCreate {
  const sourceConfig: Record<string, unknown> = {
    schema: data.source_schema,
    table: data.source_table,
  };
  if (data.source_where && data.source_where.trim()) {
    sourceConfig.where = data.source_where.trim();
  }

  const primaryKeyColumns = data.columns.filter((c) => c.is_primary_key).map((c) => c.target_column);

  return {
    name: data.name,
    description: data.description || null,
    source_type: data.source_type,
    source_config: sourceConfig,
    target_schema: data.target_schema,
    target_table: data.target_table,
    load_mode: data.load_mode,
    watermark_column: data.load_mode === 'incremental' ? data.watermark_column || null : null,
    primary_key_columns: primaryKeyColumns,
    schedule_cron: data.schedule_cron,
    enabled: data.enabled,
    batch_size: data.batch_size,
    auto_create_target: data.auto_create_target,
    columns: data.columns.map((c, idx) => ({
      source_column: c.source_column,
      source_type: c.source_type ?? null,
      target_column: c.target_column,
      target_type: c.target_type,
      transform: c.transform || null,
      nullable: c.nullable,
      is_primary_key: c.is_primary_key,
      ordinal: idx,
    })),
  };
}
