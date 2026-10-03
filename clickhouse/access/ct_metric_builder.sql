-- ClickHouse user that builds measure views (ct_api/app/metrics/builder.py).
--
-- Applied with scripts/ch_apply_access.sh, as `ct`. Idempotent; re-running is safe.
-- Like every SQL-created entity it lives in the data volume: re-run after
-- `docker volume rm control-tower-poc_clickhouse-data`.
--
-- ct_metric_builder is the DEFINER of every ct_reporting.kv_<id> view and of every
-- refreshable materialized view in ct_metric, so its rights are what those objects can
-- read. Consumers (ct_app_reader, ct_powerbi_reader) read ct_reporting only; they need
-- nothing on ct_metric, ct_events or ct_master.
--
-- Deliberately NOT granted: anything on ct_master. The kv_ views read the dv_/rv_
-- views in ct_reporting, whose own definer already reaches ct_master.

CREATE DATABASE IF NOT EXISTS ct_metric
COMMENT 'Pre-aggregated measures. Read only through ct_reporting.kv_* views; never granted to a consumer.';

-- The password below is only the local default. ct-api uses CLICKHOUSE_BUILDER_PASSWORD
-- from the repo-root .env when it is set (a strong value since 2026-10-03), and the user
-- must have that password on every server the builder reaches, local and ClickHouse Cloud:
--   ALTER USER ct_metric_builder IDENTIFIED WITH sha256_password BY '<value from .env>';
-- Never put the .env value in this file.
CREATE USER IF NOT EXISTS ct_metric_builder
    IDENTIFIED WITH sha256_password BY 'ct_metric_builder_local_pw';

-- Start from nothing, then grant exactly what is needed.
REVOKE ALL ON *.* FROM ct_metric_builder;

-- kv_ views and the kv__ support views, and reading the dv_/rv_ sources.
GRANT CREATE VIEW, DROP VIEW, SELECT ON ct_reporting.* TO ct_metric_builder;
-- Event-sourced measures read ct_events.<type>_raw.
GRANT SELECT ON ct_events.* TO ct_metric_builder;
-- Pre-aggregation: tables, refreshable MVs (which run as this user and swap tables on
-- each refresh), and SYSTEM REFRESH / WAIT / STOP VIEW.
GRANT CREATE TABLE, DROP TABLE, CREATE VIEW, DROP VIEW, SELECT, INSERT, ALTER, SYSTEM VIEWS
    ON ct_metric.* TO ct_metric_builder;
-- kv__status reads refresh state as this user (the view's definer).
GRANT SELECT ON system.view_refreshes TO ct_metric_builder;
