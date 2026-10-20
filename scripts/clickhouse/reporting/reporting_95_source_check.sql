-- ============================================================================
-- Control Tower for Clicks -- ct_master baseline and drift check, v2
--
-- Supersedes 05_base_tables_capture.sql (2026-09-09), which described the old
-- single-table layout. Two of its five assertions now report false problems and
-- its first two sections use FORMAT clauses the JDBC driver rejects.
--
-- WHEN YOU NEED THIS FILE
--
-- Rarely. The ct_master tables are created by ct_replica_writer from the feed
-- definitions in ct_config, so their shape is decided by code, not by DDL kept
-- here. Section 1 (the baseline) matters far less than it did in August, when
-- nobody could see what had been built.
--
-- Section 2 is the part worth keeping: the assertions are the nightly drift
-- check the architecture calls for. Each must return ZERO ROWS. Any row is a
-- defect and the row names it.
--
-- No FORMAT clause in the statements below -- DbVisualizer over JDBC controls
-- the output format and rejects one. The clickhouse-client form, which does
-- take FORMAT, is given as a shell comment where it applies.
-- ============================================================================


-- ---------------------------------------------------------------------------
-- 1. Baseline. Optional.
-- ---------------------------------------------------------------------------

-- The inventory worth eyeballing in a review.
SELECT
    name,
    engine,
    sorting_key,
    partition_key,
    total_rows,
    formatReadableSize(total_bytes) AS size
FROM system.tables
WHERE database = 'ct_master'
ORDER BY name;

-- The full CREATE statements. Run this one through clickhouse-client, not
-- DbVisualizer, and commit the output as generated/ct_master_base_tables.sql:
--
--   docker compose exec -T clickhouse clickhouse client --user ct \
--     --password ct_local_pw --query \
--     "SELECT replaceOne(create_table_query,'CREATE TABLE','CREATE TABLE IF NOT EXISTS')||';' \
--      FROM system.tables WHERE database='ct_master' AND engine LIKE '%MergeTree' \
--      ORDER BY name FORMAT TSVRaw" > generated/ct_master_base_tables.sql


-- ---------------------------------------------------------------------------
-- 2. Drift check. Every statement must return zero rows.
-- ---------------------------------------------------------------------------

-- 2a. Every captured table is a pair: <t>_raw and <t>_current. A missing half
--     means a writer failed partway through creating the feed. Exception: a
--     feed with keep_history = false has no _raw by design -- check any row
--     here against that setting before treating it as a fault.
SELECT base_name, has_raw, has_current
FROM
(
    SELECT replaceRegexpOne(name, '_(raw|current)$', '') AS base_name,
           max(endsWith(name, '_raw'))                   AS has_raw,
           max(endsWith(name, '_current'))               AS has_current
    FROM system.tables
    WHERE database = 'ct_master'
      AND (endsWith(name, '_raw') OR endsWith(name, '_current'))
    GROUP BY base_name
)
WHERE has_raw = 0 OR has_current = 0
ORDER BY base_name;

-- 2b. Every _current table is ReplacingMergeTree(_commitseq, is_deleted). Both
--     arguments matter: without them FINAL cannot resolve a delete on its own
--     and v_ returns rows that DB2 has deleted.
SELECT name, engine_full
FROM system.tables
WHERE database = 'ct_master'
  AND endsWith(name, '_current')
  -- Cloud names the engine SharedReplacingMergeTree(<path>, <replica>, ...); matched
  -- too since 2026-10-20 (every Cloud _current table failed this check before).
  AND NOT (match(engine_full, '^(Shared|Replicated)?ReplacingMergeTree')
           AND position(engine_full, '_commitseq, is_deleted') > 0)
ORDER BY name;

-- 2c. Every _raw table partitions by commit time, not capture time. Partition
--     by _captured_at and a catch-up after an outage piles months of history
--     into one partition and expires it all on the same day.
SELECT name, partition_key
FROM system.tables
WHERE database = 'ct_master'
  AND endsWith(name, '_raw')
  AND partition_key != 'toYYYYMM(_commit_ts)'
ORDER BY name;

-- 2d. No _current table carries a partition key. Current state is one row per
--     key; partitioning it buys nothing and blocks the merge that dedups it.
SELECT name, partition_key
FROM system.tables
WHERE database = 'ct_master'
  AND endsWith(name, '_current')
  AND partition_key != ''
ORDER BY name;

-- 2e. Every sorting key leads with tenant_id. Replica tables only (since 2026-10-20):
--     ct_master also holds api_audit_log (ct-query/ct-odata, keyed by time, no tenant)
--     and the old snapshot_pallet copies, which are not replicas.
SELECT name, sorting_key
FROM system.tables
WHERE database = 'ct_master'
  AND engine LIKE '%MergeTree'
  AND match(name, '_(raw|current)$')
  AND sorting_key NOT LIKE 'tenant_id%'
ORDER BY name;

-- 2f. tenant_id never appears in a partition key.
SELECT name, partition_key
FROM system.tables
WHERE database = 'ct_master'
  AND partition_key LIKE '%tenant_id%'
ORDER BY name;

-- 2g. A sorting key of tenant_id alone is a truncated key, not a design.
SELECT name, sorting_key
FROM system.tables
WHERE database = 'ct_master'
  AND sorting_key = 'tenant_id'
ORDER BY name;

-- 2h. tenant_id is UInt16 everywhere. ct_replica_writer declares it as
--     `UInt16 DEFAULT 1` (schema.py, TENANT_DDL) and the dictionaries in
--     reporting_20_dictionaries.sql declare UInt16 keys to match.
SELECT table, type
FROM system.columns
WHERE database = 'ct_master' AND name = 'tenant_id' AND type != 'UInt16'
ORDER BY table;

-- 2i. Every captured table carries _commit_ts. Without it the partition key,
--     the TTL and the history view all have nothing to work from.
SELECT name AS table_missing_commit_ts
FROM system.tables
WHERE database = 'ct_master'
  AND (endsWith(name, '_raw') OR endsWith(name, '_current'))
  AND name NOT IN
      (SELECT table FROM system.columns
       WHERE database = 'ct_master' AND name = '_commit_ts')
ORDER BY name;

-- 2j. Every _current has its v_ view and every _raw has its vh_ view. The
--     writer creates both; a missing one means ensure() has not run since the
--     table was made.
SELECT name AS table_name,
       if(endsWith(name, '_raw'),
          'vh_' || replaceRegexpOne(name, '_raw$', ''),
          'v_'  || replaceRegexpOne(name, '_current$', '')) AS missing_view
FROM system.tables
WHERE database = 'ct_master'
  AND (endsWith(name, '_raw') OR endsWith(name, '_current'))
  AND if(endsWith(name, '_raw'),
         'vh_' || replaceRegexpOne(name, '_raw$', ''),
         'v_'  || replaceRegexpOne(name, '_current$', ''))
      NOT IN (SELECT name FROM system.tables WHERE database = 'ct_master')
ORDER BY name;


-- ---------------------------------------------------------------------------
-- 3. Leftovers. Not an assertion -- read the list and decide.
-- ---------------------------------------------------------------------------

-- Tables from the pre-CDC build that the rebuild did not remove. They are not
-- read by anything in the current view layer, they hold stale data, and they
-- cost disk. snapshot_* is excluded: those are the batch-loaded tables and
-- belong here.
SELECT name, engine, total_rows, formatReadableSize(total_bytes) AS size
FROM system.tables
WHERE database = 'ct_master'
  AND engine LIKE '%MergeTree'
  AND NOT endsWith(name, '_raw')
  AND NOT endsWith(name, '_current')
  AND NOT startsWith(name, 'snapshot_')
ORDER BY total_bytes DESC;
