-- object: ct_odata_reader_role
-- kind: grant
-- source: scripts/clickhouse/reporting/reporting_50_roles_grants.sql

GRANT SELECT ON ct_reporting.* TO ct_odata_reader_role;

GRANT dictGet ON ct_reporting.* TO ct_odata_reader_role;

GRANT SHOW TABLES, SHOW COLUMNS ON ct_master.* TO ct_odata_reader_role;

GRANT SELECT ON system.columns TO ct_odata_reader_role;

GRANT SELECT ON system.tables TO ct_odata_reader_role;

GRANT SELECT ON system.settings TO ct_odata_reader_role;
