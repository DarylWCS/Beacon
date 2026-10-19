-- object: ct_powerbi_reader
-- kind: role
-- source: scripts/clickhouse/reporting/reporting_50_roles_grants.sql

-- Power BI: named analyst accounts are granted this role.
CREATE ROLE IF NOT EXISTS ct_powerbi_reader;
