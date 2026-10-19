-- object: ct_odata_reader_role
-- kind: role
-- source: scripts/clickhouse/reporting/reporting_50_roles_grants.sql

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
