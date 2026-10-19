-- object: ct_metric.ct_metric
-- kind: database
-- source: clickhouse/access/ct_metric_builder.sql

CREATE DATABASE IF NOT EXISTS ct_metric
COMMENT 'Pre-aggregated measures. Read only through ct_reporting.kv_* views; never granted to a consumer.';
