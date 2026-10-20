-- DESIGN OF RECORD (2026-10-19): the objects in this file are also in clickhouse/schema/,
-- one file per object, which the schema manager (ct-config -> Schema) checks every server
-- against. Change both until the numbered steps become wrappers (schema manager plan, Phase 4).

-- Read-only ClickHouse user for the Beacon assistant (ct_api/app/ai).
--
-- Applied with scripts/ch_apply_access.sh. SQL-driven rather than a users.d XML file
-- on purpose: GRANT gives a real per-database allowlist, which the XML user definition
-- cannot express. (`<databases>` inside a users.d <user> is row-policy syntax, not an
-- access list -- using it there stops the server from starting.)
--
-- This is the second line of defence behind app/ai/sql_guard.py. Even if a validator
-- bypass were found, this user cannot write, cannot run DDL, cannot change settings,
-- and can only see the three databases granted below. Catalogue metadata (system.columns)
-- is read by the `ct` user at bootstrap time, never by this user at request time.
--
-- Everything here is idempotent; re-running is safe. Entities live in ClickHouse's access
-- storage inside the data volume, so they survive a restart but NOT a volume rebuild --
-- re-run this script after `docker volume rm control-tower-poc_clickhouse-data`.

CREATE SETTINGS PROFILE IF NOT EXISTS ct_ai_profile SETTINGS
    readonly = 1,
    max_execution_time = 15,
    max_result_rows = 10000,
    result_overflow_mode = 'break',
    max_memory_usage = 2000000000,
    max_rows_to_read = 500000000,
    max_bytes_to_read = 20000000000;

-- The password below is only the local default. ct-api uses CLICKHOUSE_AI_PASSWORD from
-- the repo-root .env when it is set (a strong value since 2026-10-09), and the user must
-- have that password on every server Beacon reaches, local and ClickHouse Cloud. On
-- Cloud, apply this file as `default` with the password swapped in:
--   CREATE USER ct_ai IDENTIFIED WITH sha256_password BY '<value from .env>' ...
--   ALTER USER ct_ai IDENTIFIED WITH sha256_password BY '<value from .env>';
-- Never put the .env value in this file. Without the user, every assistant preview and
-- query card fails with code 516 (authentication failed).
CREATE USER IF NOT EXISTS ct_ai
    IDENTIFIED WITH plaintext_password BY 'ct_ai_local_pw'
    SETTINGS PROFILE ct_ai_profile;

-- An hourly ceiling on top of the per-query caps, so a runaway loop is bounded too.
CREATE QUOTA IF NOT EXISTS ct_ai_quota
    FOR INTERVAL 1 hour MAX queries = 2000, read_rows = 2000000000, execution_time = 1800
    TO ct_ai;

-- The allowlist. Nothing else is reachable: not `public`, not `system`, not `default`.
GRANT SELECT ON ct.* TO ct_ai;
GRANT SELECT ON ct_events.* TO ct_ai;
GRANT SELECT ON ct_master.* TO ct_ai;

-- Belt and braces: revoke anything a previous revision of this file may have granted.
REVOKE ALL ON system.* FROM ct_ai;
REVOKE ALL ON default.* FROM ct_ai;

-- Measure views. Beacon's assistant previews metrics through the same /values engine,
-- which reads ct_reporting.kv_<id>; ct_app_reader (reporting step 50) grants exactly that.
GRANT ct_app_reader TO ct_ai;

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
