-- object: ct_metric_builder
-- kind: grant
-- source: clickhouse/access/ct_metric_builder.sql

-- Start from nothing, then grant exactly what is needed. Step 70's grants (dictGet on
-- ct_admin.tenant_of_user and the row-policy rights, at the end of this file) used to
-- live in a separate script that had to be re-run after this REVOKE; here they are
-- applied together.
REVOKE ALL ON *.* FROM ct_metric_builder;

-- kv_ views and the kv__ support views, and reading the dv_/rv_ sources.
GRANT CREATE VIEW, DROP VIEW, SELECT ON ct_reporting.* TO ct_metric_builder;

-- Event-sourced measures read ct_events.<type>_raw.
GRANT SELECT ON ct_events.* TO ct_metric_builder;

-- Pre-aggregation: tables, refreshable MVs (which run as this user and swap tables on
-- each refresh), and SYSTEM REFRESH / WAIT / STOP VIEW.
GRANT CREATE TABLE, DROP TABLE, CREATE VIEW, DROP VIEW, SELECT, INSERT, ALTER, SYSTEM VIEWS ON ct_metric.* TO ct_metric_builder;

-- kv__status reads refresh state as this user (the view's definer).
GRANT SELECT ON system.view_refreshes TO ct_metric_builder;

GRANT CREATE TABLE, INSERT, SELECT ON ct_plan.* TO ct_metric_builder;

GRANT dictGet ON ct_admin.tenant_of_user TO ct_metric_builder;

GRANT CREATE ROW POLICY, ALTER ROW POLICY, DROP ROW POLICY ON ct_metric.* TO ct_metric_builder;

GRANT CREATE ROW POLICY, ALTER ROW POLICY, DROP ROW POLICY ON ct_plan.* TO ct_metric_builder;
