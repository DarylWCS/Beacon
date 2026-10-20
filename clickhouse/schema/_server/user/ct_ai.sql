-- object: ct_ai
-- kind: user
-- password_env: CLICKHOUSE_AI_PASSWORD
-- source: clickhouse/access/ct_ai_user.sql

-- The password is never in this file: ct-api puts in the value of the
-- env var named in password_env when it creates the user (plan P9).
CREATE USER IF NOT EXISTS ct_ai
    IDENTIFIED WITH sha256_password BY '{password}'
    SETTINGS PROFILE ct_ai_profile;
