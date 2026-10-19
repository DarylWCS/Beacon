-- object: test_analyst
-- kind: user
-- password_env: CLICKHOUSE_TEST_ANALYST_PASSWORD
-- source: scripts/clickhouse/reporting/reporting_50_roles_grants.sql

-- The password is never in this file: ct-api puts in the value of the
-- env var named in password_env when it creates the user (plan P9).
CREATE USER IF NOT EXISTS test_analyst IDENTIFIED WITH sha256_password BY '{password}';
