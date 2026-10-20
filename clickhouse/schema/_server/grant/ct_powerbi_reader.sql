-- object: ct_powerbi_reader
-- kind: grant
-- source: scripts/clickhouse/reporting/reporting_50_roles_grants.sql

GRANT SELECT ON ct_reporting.* TO ct_powerbi_reader;

-- Dictionaries are resolved inside the views by the definer, but a consumer
-- calling dictGet directly (a Power BI analyst enriching a query) also needs:
GRANT dictGet ON ct_reporting.* TO ct_powerbi_reader;
