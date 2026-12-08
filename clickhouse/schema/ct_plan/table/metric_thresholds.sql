-- object: ct_plan.metric_thresholds
-- kind: table
-- source: ct_api/app/metrics/support_ddl.py

CREATE TABLE IF NOT EXISTS ct_plan.metric_thresholds
(
    sync_version        UInt64,
    metric_id           String,
    tenant_id           UInt16,
    company_code        String,
    warehouse_key       String,
    effective_from      Date,
    red_op              String,
    red_value           Nullable(Float64),
    amber_op            String,
    amber_value         Nullable(Float64),
    green_op            String,
    green_value         Nullable(Float64),
    definition_version  Int64
)
ENGINE = MergeTree
ORDER BY (sync_version, metric_id, tenant_id, company_code, warehouse_key, effective_from)
COMMENT 'Metric thresholds, parsed. Master copy is ct_config.metrics. Written only by ct-api.';
