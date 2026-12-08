-- object: ct_plan.measure_catalog
-- kind: table
-- source: ct_api/app/metrics/support_ddl.py

CREATE TABLE IF NOT EXISTS ct_plan.measure_catalog
(
    sync_version        UInt64,
    measure_id          String,
    display_name        String,
    aggregate           String,
    source              String,
    time_column         String,
    detail_level        String,
    filter              String,
    definition          String,
    owner               String,
    standard_ref        String,
    definition_version  Int64,
    mode                String,
    refresh_minutes     Nullable(Int64),
    build_status        String,
    built_at            Nullable(DateTime)
)
ENGINE = MergeTree
ORDER BY (sync_version, measure_id)
COMMENT 'The measure catalogue, a copy of ct_config.accumulators. Written only by ct-api.';
