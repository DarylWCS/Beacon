import type { BatchFeedFormValues } from '../../lib/schemas/batchFeed';
import type { BatchFeedCreate } from '../../types/batchFeed';

export function formToCreatePayload(data: BatchFeedFormValues): BatchFeedCreate {
  // A csv source is a file spec, not a schema/table. The schema and table keys are
  // still written as labels -- they are stamped on the ct.replica envelope -- but the
  // poller ignores the feed entirely, keyed on source_type.
  const sourceConfig: Record<string, unknown> =
    data.source_type === 'csv'
      ? {
          file: data.source_file.trim(),
          delimiter: data.source_delimiter || ',',
          encoding: data.source_encoding || 'utf-8-sig',
          null_token: data.source_null_token ?? '',
          business_date_from: data.source_business_date_from,
          schema: data.source_schema?.trim() || 'CSV',
          table: data.source_table?.trim() || data.target_table,
        }
      : { schema: data.source_schema, table: data.source_table };
  if (data.source_type !== 'csv' && data.source_where && data.source_where.trim()) {
    sourceConfig.where = data.source_where.trim();
  }

  const targetConfig: Record<string, unknown> = {};
  if (data.destination_type === 'snowflake') {
    if (data.snowflake_database?.trim()) targetConfig.database = data.snowflake_database.trim();
    if (data.snowflake_warehouse?.trim()) targetConfig.warehouse = data.snowflake_warehouse.trim();
    targetConfig.schema = data.target_schema;
    targetConfig.table = data.target_table;
  } else if (data.destination_type === 'clickhouse') {
    if (data.clickhouse_database?.trim()) targetConfig.database = data.clickhouse_database.trim();
  }

  const primaryKeyColumns = data.columns.filter((c) => c.is_primary_key).map((c) => c.target_column);

  return {
    name: data.name,
    description: data.description || null,
    source_type: data.source_type,
    source_config: sourceConfig,
    source_connection_id: data.source_connection_id || null,
    target_type: data.destination_type,
    target_config: targetConfig,
    target_connection_id: data.target_connection_id || null,
    target_schema: data.target_schema,
    target_table: data.target_table,
    load_mode: data.load_mode,
    watermark_column: data.load_mode === 'incremental' ? data.watermark_column || null : null,
    snapshot_date_column: data.load_mode === 'snapshot_append' ? data.snapshot_date_column || 'snapshot_date' : null,
    primary_key_columns: primaryKeyColumns,
    // cdc feeds are driven by the CDC poller, never by cron
    schedule_cron: data.load_mode === 'cdc' ? null : data.schedule_cron,
    enabled: data.enabled,
    batch_size: data.batch_size,
    auto_create_target: data.auto_create_target,
    keep_history: data.load_mode === 'cdc' ? data.keep_history : true,
    retention_months: data.load_mode === 'cdc' ? data.retention_months ?? null : null,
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
