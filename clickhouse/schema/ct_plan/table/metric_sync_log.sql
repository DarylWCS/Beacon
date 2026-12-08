-- object: ct_plan.metric_sync_log
-- kind: table
-- source: ct_api/app/metrics/support_ddl.py

CREATE TABLE IF NOT EXISTS ct_plan.metric_sync_log
(
    sync_version    UInt64,
    pushed_at       DateTime64(3, 'UTC'),
    content_hash    String,
    threshold_rows  UInt32,
    metric_rows     UInt32,
    catalog_rows    UInt32
)
ENGINE = MergeTree
ORDER BY sync_version
COMMENT 'One row per update of measure_catalog, metric_thresholds and metric_definitions. The newest sync_version is the set the kv__ views show. Written only by ct-api.';
