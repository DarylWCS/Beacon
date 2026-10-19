-- object: ct_admin.tenant_of_user
-- kind: dictionary
-- source: scripts/clickhouse/reporting/reporting_70_tenant_scope.py

CREATE OR REPLACE DICTIONARY ct_admin.tenant_of_user
(user String, tenant_id UInt16)
PRIMARY KEY user
SOURCE(CLICKHOUSE(QUERY 'SELECT user, tenant_id FROM ct_admin.tenant_users FINAL WHERE is_deleted = 0'))
LAYOUT(COMPLEX_KEY_HASHED())
LIFETIME(MIN 30 MAX 60);
