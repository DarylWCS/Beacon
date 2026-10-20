-- object: ct_ai_quota
-- kind: quota
-- source: clickhouse/access/ct_ai_user.sql

-- An hourly ceiling on top of the per-query caps, so a runaway loop is bounded too.
CREATE QUOTA IF NOT EXISTS ct_ai_quota
    FOR INTERVAL 1 hour MAX queries = 2000, read_rows = 2000000000, execution_time = 1800
    TO ct_ai;
