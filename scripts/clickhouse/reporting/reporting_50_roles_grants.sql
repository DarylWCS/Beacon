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

-- Measure views (ct_reporting.kv_<id>) and their support views (kv__catalog,
-- kv__status, kv__thresholds) are built by the Config API as ct_metric_builder,
-- which is created by control-tower-poc/clickhouse/access/ct_metric_builder.sql,
-- not here. It is their definer, so the grants above already cover them. Its
-- pre-aggregation tables live in ct_metric, which no consumer is granted.

-- Deliberately NOT granted to anybody: ct_master.*, ct_event.*, ct_metric.*.
-- The hardening checklist (readonly profile, revoked table functions, no
-- system.* access) applies when real consumer accounts are created — see
-- Architecture Summary v0.2 §12.
