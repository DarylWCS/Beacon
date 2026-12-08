-- object: ct_plan.metric_definitions
-- kind: table
-- source: ct_api/app/metrics/support_ddl.py

CREATE TABLE IF NOT EXISTS ct_plan.metric_definitions
(
    sync_version        UInt64,
    metric_id           String,
    display_name        String,
    description         String,
    formula             String,
    measures            String,
    breakdowns          String,
    unit                String,
    red                 String,
    amber               String,
    green               String,
    company_overrides   String,
    compare_last_year   UInt8,
    owner               String,
    standard_ref        String,
    definition_version  Int64,
    created_at          Nullable(DateTime),
    updated_at          Nullable(DateTime),
    changed_at          Nullable(DateTime)
)
ENGINE = MergeTree
ORDER BY (sync_version, metric_id)
COMMENT 'Metric definitions, a copy of ct_config.metrics. Written only by ct-api.';
