-- DESIGN OF RECORD (2026-10-19): the objects in this file are also in clickhouse/schema/,
-- one file per object, which the schema manager (ct-config -> Schema) checks every server
-- against. Change both until the numbered steps become wrappers (schema manager plan, Phase 4).

-- ============================================================================
-- Control Tower for Clicks -- reporting build, step 50
-- Roles and grants
--
-- One database-level grant per consumer -- never a grant on ct_master, and
-- never a name-pattern grant (View Layer Spec 3.3: wildcard grants silently
-- extend to future objects). The views carry definer rights, which is what
-- makes the single grant sufficient.
--
-- NOTE: roles are server-level objects, not contents of ct_reporting. Dropping
-- and rebuilding ct_reporting does not remove them.
--
-- Multi-tenant later: these become per-tenant (ct_tenant_<t>_reader) granted on
-- per-tenant exposure databases. Nothing here needs renaming.
-- ============================================================================

-- Power BI: named analyst accounts are granted this role.
CREATE ROLE IF NOT EXISTS ct_powerbi_reader;
GRANT SELECT ON ct_reporting.* TO ct_powerbi_reader;

-- Control Tower UI: the application service account is granted this role.
CREATE ROLE IF NOT EXISTS ct_app_reader;
GRANT SELECT ON ct_reporting.* TO ct_app_reader;

-- Dictionaries are resolved inside the views by the definer, but a consumer
-- calling dictGet directly (a Power BI analyst enriching a query) also needs:
GRANT dictGet ON ct_reporting.* TO ct_powerbi_reader, ct_app_reader;

-- Example named account (uncomment and set a real password):
 CREATE USER IF NOT EXISTS test_analyst IDENTIFIED BY 'WC55pwd1';
 GRANT ct_powerbi_reader TO test_analyst;

-- ct-odata (the OData API, docs/superpowers/specs/2026-10-19-control-tower-odata-api-design.md)
-- reads through its own account, registered as a reader of ONE tenant so the
-- tenant_scope row policy limits every ct_reporting view to it:
--     PUT /api/v1/tenants/readers/ct_odata_reader   {"tenant_id": 1}
-- Never point ct-odata at default or another service account: they read every tenant.
--
-- Beyond ct_reporting it needs metadata only: system.columns / system.tables to
-- build $metadata, the sorting keys of ct_master.<t>_current (the rv_ entity keys),
-- and system.settings for its health check. SHOW on ct_master makes those tables
-- visible in system.tables and system.columns; it reads no rows (no SELECT).
CREATE ROLE IF NOT EXISTS ct_odata_reader_role;
GRANT SELECT ON ct_reporting.* TO ct_odata_reader_role;
GRANT dictGet ON ct_reporting.* TO ct_odata_reader_role;
GRANT SHOW TABLES, SHOW COLUMNS ON ct_master.* TO ct_odata_reader_role;
GRANT SELECT ON system.columns TO ct_odata_reader_role;
GRANT SELECT ON system.tables TO ct_odata_reader_role;
GRANT SELECT ON system.settings TO ct_odata_reader_role;

-- readonly = 2: no writes or DDL, but the client may still set per-query settings
-- (clickhouse-connect sends some on every query; readonly = 1 would refuse them).
-- max_result_rows must be at least the largest odata_page_size + 1 (spec D14);
-- ct-odata asks for page + 1 rows to know whether there is a next page.
CREATE SETTINGS PROFILE IF NOT EXISTS ct_odata_profile SETTINGS
    readonly = 2,
    max_result_rows = 50001 MAX 50001,
    result_overflow_mode = 'throw' CONST,
    max_execution_time = 120 MAX 300;

-- Set the password by hand; it is stored only as the ct-config connection's secret.
-- CREATE USER IF NOT EXISTS ct_odata_reader IDENTIFIED WITH sha256_password BY '<set me>'
--     SETTINGS PROFILE ct_odata_profile;
-- GRANT ct_odata_reader_role TO ct_odata_reader;
-- SET DEFAULT ROLE ct_odata_reader_role TO ct_odata_reader;

-- Measure views (ct_reporting.kv_<id>) and their support views (kv__catalog,
-- kv__status, kv__thresholds, kv__metrics) are built by the Config API as ct_metric_builder,
-- which is created by control-tower-poc/clickhouse/access/ct_metric_builder.sql,
-- not here. It is their definer, so the grants above already cover them. Its
-- pre-aggregation tables live in ct_metric, which no consumer is granted.

-- Deliberately NOT granted to anybody: SELECT on ct_master.*, ct_event.*, ct_metric.*
-- (ct_odata_reader_role's SHOW on ct_master is metadata, not rows).
-- The hardening checklist (readonly profile, revoked table functions, no
-- system.* access) applies when real consumer accounts are created — see
-- Architecture Summary v0.2 §12.
