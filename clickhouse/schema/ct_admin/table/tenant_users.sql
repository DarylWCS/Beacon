-- object: ct_admin.tenant_users
-- kind: table
-- source: scripts/clickhouse/reporting/reporting_70_tenant_scope.py

CREATE TABLE IF NOT EXISTS ct_admin.tenant_users
(user String, tenant_id UInt16, version DateTime64(3), is_deleted UInt8)
ENGINE = ReplacingMergeTree(version, is_deleted) ORDER BY user;
