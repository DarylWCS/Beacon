-- object: ct_odata_profile
-- kind: settings_profile
-- source: scripts/clickhouse/reporting/reporting_50_roles_grants.sql

-- readonly = 2: no writes or DDL, but the client may still set per-query settings
-- (clickhouse-connect sends some on every query; readonly = 1 would refuse them).
-- max_result_rows must be at least the largest odata_page_size + 1 (spec D14);
-- ct-odata asks for page + 1 rows to know whether there is a next page.
CREATE SETTINGS PROFILE IF NOT EXISTS ct_odata_profile SETTINGS
    readonly = 2,
    max_result_rows = 50001 MAX 50001,
    result_overflow_mode = 'throw' CONST,
    max_execution_time = 120 MAX 300;
