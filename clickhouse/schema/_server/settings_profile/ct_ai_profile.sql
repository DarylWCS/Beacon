-- object: ct_ai_profile
-- kind: settings_profile
-- source: clickhouse/access/ct_ai_user.sql

CREATE SETTINGS PROFILE IF NOT EXISTS ct_ai_profile SETTINGS
    readonly = 1,
    max_execution_time = 15,
    max_result_rows = 10000,
    result_overflow_mode = 'break',
    max_memory_usage = 2000000000,
    max_rows_to_read = 500000000,
    max_bytes_to_read = 20000000000;

-- No query cache in this profile. Newer ClickHouse (Cloud, 2026-10) refuses
-- use_query_cache together with result_overflow_mode = 'break' (code 731, on every query
-- including SELECT 1), and 'break' is the one that matters: a capped result instead of
-- an error. An earlier revision set use_query_cache here; this statement removes it on
-- servers that still have it (ALTER ... SETTINGS replaces the whole list).
ALTER SETTINGS PROFILE ct_ai_profile SETTINGS
    readonly = 1,
    max_execution_time = 15,
    max_result_rows = 10000,
    result_overflow_mode = 'break',
    max_memory_usage = 2000000000,
    max_rows_to_read = 500000000,
    max_bytes_to_read = 20000000000;
