-- object: ct_metric_builder
-- kind: user
-- password_env: CLICKHOUSE_BUILDER_PASSWORD
-- source: clickhouse/access/ct_metric_builder.sql

-- The password is never in this file: ct-api puts in the value of the
-- env var named in password_env when it creates the user (plan P9).
CREATE USER IF NOT EXISTS ct_metric_builder
    IDENTIFIED WITH sha256_password BY '{password}';
