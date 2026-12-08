-- Schema invariants: every query must return ZERO rows. A row is a failure and names
-- the object (first column) and what is wrong (second column).
--
-- Run by the schema manager's check (ct_api/app/schema/check.py) on every target, every
-- night and on "Check now". Each query starts with a `-- name:` line (the id shown on the
-- Overview) and a `-- says:` line (what a failure means); queries are separated by `;`
-- on its own line. Read-only. Drawn from the schema manager spec and
-- scripts/clickhouse/reporting/reporting_95_source_check.sql.

-- name: raw_without_ttl
-- says: a replica history table keeps every change for ever; set the feed's retention and add the TTL through a schema change
SELECT concat(database, '.', name) AS object, 'no TTL on _commit_ts' AS problem
FROM system.tables
WHERE database = 'ct_master' AND endsWith(name, '_raw') AND engine LIKE '%MergeTree'
  AND NOT match(create_table_query, 'TTL\\s+toDateTime\\(_commit_ts\\)')
ORDER BY object
;

-- name: current_not_replacing
-- says: a replica current table must be ReplacingMergeTree(_commitseq, is_deleted), or FINAL keeps every version
SELECT concat(database, '.', name) AS object, engine AS problem
FROM system.tables
WHERE database = 'ct_master' AND endsWith(name, '_current') AND engine NOT LIKE '%ReplacingMergeTree'
ORDER BY object
;

-- name: final_over_non_replacing
-- says: a v_ view applies FINAL to a table whose engine cannot collapse versions
SELECT concat(v.database, '.', v.name) AS object, concat('reads ', t.name, ' (', t.engine, ')') AS problem
FROM system.tables AS v
INNER JOIN system.tables AS t
    ON t.database = v.database AND t.name = concat(substring(v.name, 3), '_current')
WHERE v.database = 'ct_master' AND startsWith(v.name, 'v_') AND v.engine = 'View'
  AND positionCaseInsensitive(v.create_table_query, ' FINAL') > 0
  AND t.engine NOT LIKE '%ReplacingMergeTree'
ORDER BY object
;

-- name: raw_current_pair
-- says: a replica table is missing its partner (_raw without _current or the reverse)
SELECT concat('ct_master.', base, if(has_raw, '_raw', '_current')) AS object,
       if(has_raw, 'no _current table', 'no _raw table') AS problem
FROM
(
    SELECT replaceRegexpOne(name, '_(raw|current)$', '') AS base,
           countIf(endsWith(name, '_raw')) > 0 AS has_raw,
           countIf(endsWith(name, '_current')) > 0 AS has_current
    FROM system.tables
    WHERE database = 'ct_master' AND match(name, '_(raw|current)$') AND engine LIKE '%MergeTree'
      AND NOT startsWith(name, 'pallet')
    GROUP BY base
)
WHERE has_raw != has_current
ORDER BY object
;

-- name: rv_without_rh
-- says: a reporting view of current state has no history twin (every cdc feed keeps history)
SELECT concat('ct_reporting.', name) AS object, 'no rh_ view' AS problem
FROM system.tables
WHERE database = 'ct_reporting' AND startsWith(name, 'rv_')
  AND concat('rh_', substring(name, 4)) NOT IN
      (SELECT name FROM system.tables WHERE database = 'ct_reporting' AND startsWith(name, 'rh_'))
ORDER BY object
;

-- name: tenant_table_without_policy
-- says: a table holding tenant data has no tenant_scope row policy, so a direct reader of a view over it sees every tenant
SELECT concat(t.database, '.', t.name) AS object, 'no tenant_scope row policy' AS problem
FROM system.tables AS t
INNER JOIN system.columns AS c ON c.database = t.database AND c.table = t.name
WHERE t.database IN ('ct_master', 'ct_metric', 'ct_events', 'ct_plan') AND c.name = 'tenant_id'
  AND t.engine NOT IN ('View', 'MaterializedView', 'Dictionary')
  AND NOT startsWith(t.name, '.tmp')
  AND (t.database, t.name) NOT IN
      (SELECT database, `table` FROM system.row_policies WHERE short_name = 'tenant_scope')
ORDER BY object
;

-- name: pallet_eod_behind
-- says: the nightly pallet end-of-day refresh has not written yesterday; see system.view_refreshes, then redo the missing days (clickhouse/snapshots/pallet_eod.sql section 4)
SELECT 'ct_master.pallet_eod' AS object, concat('latest day ', toString(e.d)) AS problem
FROM (SELECT max(snapshot_date) AS d FROM ct_master.pallet_eod) AS e,
     (SELECT count() AS n FROM ct_master.vh_scwt_pallet) AS h
WHERE h.n > 0 AND e.d < toDate(now('Africa/Johannesburg')) - 1
UNION ALL
SELECT 'ct_master.pallet_detail_eod' AS object, concat('latest day ', toString(e.d)) AS problem
FROM (SELECT max(snapshot_date) AS d FROM ct_master.pallet_detail_eod) AS e,
     (SELECT count() AS n FROM ct_master.vh_scwt_pallet_detail) AS h
WHERE h.n > 0 AND e.d < toDate(now('Africa/Johannesburg')) - 1
ORDER BY object
;

-- name: refresh_failing
-- says: a refreshable materialised view's last run failed (pallet end of day, a pre-aggregated measure); the problem is its exception
SELECT concat(database, '.', view) AS object, substring(exception, 1, 300) AS problem
FROM system.view_refreshes
WHERE exception != ''
ORDER BY object
;

-- name: metric_sync_orphan_view
-- says: kv__catalog, kv__thresholds or kv__metrics still carries its rows as VALUES instead of reading the ct_plan tables; redeploy ct-api, or POST /api/v1/accumulators/build
SELECT concat(database, '.', name) AS object, 'the definition still holds VALUES' AS problem
FROM system.tables
WHERE database = 'ct_reporting' AND name IN ('kv__catalog', 'kv__thresholds', 'kv__metrics')
  AND position(create_table_query, 'VALUES') > 0
ORDER BY object
;
