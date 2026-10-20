-- object: ct_tenant_reader
-- kind: settings_profile
-- source: scripts/clickhouse/reporting/reporting_70_tenant_scope.py

CREATE SETTINGS PROFILE OR REPLACE ct_tenant_reader
SETTINGS query_cache_share_between_users = 0 CONST
TO ct_powerbi_reader, ct_app_reader;
