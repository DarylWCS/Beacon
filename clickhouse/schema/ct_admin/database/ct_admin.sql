-- object: ct_admin.ct_admin
-- kind: database
-- source: scripts/clickhouse/reporting/reporting_70_tenant_scope.py

CREATE DATABASE IF NOT EXISTS ct_admin COMMENT 'Tenant registry copies for row policies; written by ct-api';
