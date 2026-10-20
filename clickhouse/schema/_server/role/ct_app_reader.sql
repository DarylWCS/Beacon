-- object: ct_app_reader
-- kind: role
-- source: scripts/clickhouse/reporting/reporting_50_roles_grants.sql

-- Control Tower UI: the application service account is granted this role.
CREATE ROLE IF NOT EXISTS ct_app_reader;
