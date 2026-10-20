-- object: ct_reporting.ct_reporting
-- kind: database
-- source: scripts/clickhouse/reporting/reporting_00_database.sql

CREATE DATABASE IF NOT EXISTS ct_reporting
COMMENT 'Control Tower exposed view layer -- consumers read here, never ct_master';
