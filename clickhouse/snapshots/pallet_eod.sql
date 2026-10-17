-- ============================================================================
-- Control Tower -- pallet end-of-day positions, from history by commit time
--
-- The position at the end of day D is, per key, the latest version with
-- _commit_ts before Johannesburg midnight of D + 1, unless it is a delete. The
-- as-of views hold that query; a refreshable view appends the day just ended at
-- 00:30 Johannesburg; section 4 fills every past day the history covers.
-- Design: docs/superpowers/specs/2026-10-17-pallet-end-of-day-snapshots-design.md
--
-- RUN AS: default (or any user with CREATE on ct_master), on ClickHouse Cloud.
-- RUN AFTER: the feeds csnx-scwt_pallet and scwt_pallet_detail are cdc, have been
--            loaded with `ct-csv-feed audit-load` and reconciled, and
--            ct_master.v_ / vh_scwt_pallet[_detail] return rows. The CREATE TABLE
--            statements copy their column list from v_, so it must exist first.
-- THEN: reporting step 70 `policies` (the _eod tables carry tenant_id).
--
-- Idempotent: IF NOT EXISTS / OR REPLACE throughout, and the _eod tables are
-- ReplacingMergeTree on (tenant_id, snapshot_date, key), so re-running the fill
-- replaces days rather than doubling them.
--
-- Schedule: ClickHouse Cloud runs refresh schedules in UTC. 00:30
-- Africa/Johannesburg (UTC+2, no daylight saving) = 22:30 UTC the day before.
-- ============================================================================

-- ---------------------------------------------------------------------------
-- 1. The position as of a moment
-- ---------------------------------------------------------------------------

CREATE OR REPLACE VIEW ct_master.pallet_detail_asof AS
SELECT * EXCEPT (_op, _commitseq, _intentseq, _commit_ts, _captured_at, _ingested_at)
FROM (
    SELECT *
    FROM ct_master.vh_scwt_pallet_detail
    WHERE _commit_ts < {cutoff:DateTime64(3)}
    ORDER BY tenant_id, cpy_cd, facl, whse, pld_seq, pallet_seq, _commitseq DESC
    LIMIT 1 BY tenant_id, cpy_cd, facl, whse, pld_seq, pallet_seq
)
WHERE _op != 'D';

CREATE OR REPLACE VIEW ct_master.pallet_asof AS
SELECT * EXCEPT (_op, _commitseq, _intentseq, _commit_ts, _captured_at, _ingested_at)
FROM (
    SELECT *
    FROM ct_master.vh_scwt_pallet
    WHERE _commit_ts < {cutoff:DateTime64(3)}
    ORDER BY tenant_id, cpy_cd, facl, whse, pallet_seq, _commitseq DESC
    LIMIT 1 BY tenant_id, cpy_cd, facl, whse, pallet_seq
)
WHERE _op != 'D';

-- ---------------------------------------------------------------------------
-- 2. End-of-day tables: snapshot_date + every column of v_ (WHERE 0: empty)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS ct_master.pallet_detail_eod
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMM(snapshot_date)
ORDER BY (tenant_id, snapshot_date, cpy_cd, facl, whse, pld_seq, pallet_seq)
TTL snapshot_date + INTERVAL 3 YEAR
COMMENT 'Pallet lines at the end of each day (Johannesburg), from vh_scwt_pallet_detail by _commit_ts. One row per line per day; read with FINAL.'
AS
SELECT toDate('1970-01-01') AS snapshot_date, *
FROM ct_master.v_scwt_pallet_detail
WHERE 0;

CREATE TABLE IF NOT EXISTS ct_master.pallet_eod
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMM(snapshot_date)
ORDER BY (tenant_id, snapshot_date, cpy_cd, facl, whse, pallet_seq)
TTL snapshot_date + INTERVAL 3 YEAR
COMMENT 'Pallets at the end of each day (Johannesburg), from vh_scwt_pallet by _commit_ts. One row per pallet per day; read with FINAL.'
AS
SELECT toDate('1970-01-01') AS snapshot_date, *
FROM ct_master.v_scwt_pallet
WHERE 0;

-- ---------------------------------------------------------------------------
-- 3. Every night: the day that has just ended
-- ---------------------------------------------------------------------------

CREATE MATERIALIZED VIEW IF NOT EXISTS ct_master.pallet_detail_eod_mv
REFRESH EVERY 1 DAY OFFSET 22 HOUR 30 MINUTE
APPEND TO ct_master.pallet_detail_eod
AS
SELECT toDate(now('Africa/Johannesburg')) - 1 AS snapshot_date, *
FROM ct_master.pallet_detail_asof(
    cutoff = toDateTime64(toDate(now('Africa/Johannesburg')), 3, 'Africa/Johannesburg'));

CREATE MATERIALIZED VIEW IF NOT EXISTS ct_master.pallet_eod_mv
REFRESH EVERY 1 DAY OFFSET 22 HOUR 30 MINUTE
APPEND TO ct_master.pallet_eod
AS
SELECT toDate(now('Africa/Johannesburg')) - 1 AS snapshot_date, *
FROM ct_master.pallet_asof(
    cutoff = toDateTime64(toDate(now('Africa/Johannesburg')), 3, 'Africa/Johannesburg'));

-- ---------------------------------------------------------------------------
-- 4. Fill every past day the history covers: from the day of the earliest
--    version (the derived start of the audit window) to yesterday. Also the
--    way to redo days after late changes: narrow `days` to the ones affected.
-- ---------------------------------------------------------------------------

INSERT INTO ct_master.pallet_detail_eod
WITH
    (SELECT toDate(min(_commit_ts), 'Africa/Johannesburg') FROM ct_master.vh_scwt_pallet_detail) AS first_day,
    toDate(now('Africa/Johannesburg')) - 1 AS last_day,
    arrayMap(i -> first_day + i, range(toUInt32(dateDiff('day', first_day, last_day) + 1))) AS days
SELECT * EXCEPT (_op, _commitseq, _intentseq, _commit_ts, _captured_at, _ingested_at)
FROM (
    SELECT d AS snapshot_date, *
    FROM ct_master.vh_scwt_pallet_detail
    ARRAY JOIN days AS d
    WHERE _commit_ts < toDateTime64(d + 1, 3, 'Africa/Johannesburg')
    ORDER BY snapshot_date, tenant_id, cpy_cd, facl, whse, pld_seq, pallet_seq, _commitseq DESC
    LIMIT 1 BY snapshot_date, tenant_id, cpy_cd, facl, whse, pld_seq, pallet_seq
)
WHERE _op != 'D';

INSERT INTO ct_master.pallet_eod
WITH
    (SELECT toDate(min(_commit_ts), 'Africa/Johannesburg') FROM ct_master.vh_scwt_pallet) AS first_day,
    toDate(now('Africa/Johannesburg')) - 1 AS last_day,
    arrayMap(i -> first_day + i, range(toUInt32(dateDiff('day', first_day, last_day) + 1))) AS days
SELECT * EXCEPT (_op, _commitseq, _intentseq, _commit_ts, _captured_at, _ingested_at)
FROM (
    SELECT d AS snapshot_date, *
    FROM ct_master.vh_scwt_pallet
    ARRAY JOIN days AS d
    WHERE _commit_ts < toDateTime64(d + 1, 3, 'Africa/Johannesburg')
    ORDER BY snapshot_date, tenant_id, cpy_cd, facl, whse, pallet_seq, _commitseq DESC
    LIMIT 1 BY snapshot_date, tenant_id, cpy_cd, facl, whse, pallet_seq
)
WHERE _op != 'D';

-- ---------------------------------------------------------------------------
-- 5. Grants: consumers read the _eod tables through ct_reporting dv_ views, as
--    the views' DEFINER. Nothing to grant here. Tenant policies: step 70.
-- ---------------------------------------------------------------------------

-- ---------------------------------------------------------------------------
-- 6. Checks
-- ---------------------------------------------------------------------------

-- a) the refreshes are scheduled and have not failed
SELECT view, status, last_success_time, next_refresh_time, exception
FROM system.view_refreshes
WHERE database = 'ct_master' AND view LIKE 'pallet%eod_mv';

-- b) one row per key per day, and a plausible count for each day
SELECT snapshot_date, count() AS rows, uniq(tenant_id, cpy_cd, facl, whse, pld_seq, pallet_seq) AS keys
FROM ct_master.pallet_detail_eod FINAL
GROUP BY snapshot_date ORDER BY snapshot_date DESC LIMIT 14;

-- c) the position now from history equals the live table (the as-of view is right)
SELECT
    (SELECT count() FROM ct_master.v_scwt_pallet_detail) AS live_rows,
    (SELECT count() FROM ct_master.pallet_detail_asof(cutoff = now64(3))) AS asof_now_rows;

-- ---------------------------------------------------------------------------
-- Rollback (manual; do not run as part of the build)
-- ---------------------------------------------------------------------------
-- DROP VIEW  IF EXISTS ct_master.pallet_detail_eod_mv;
-- DROP VIEW  IF EXISTS ct_master.pallet_eod_mv;
-- DROP TABLE IF EXISTS ct_master.pallet_detail_eod;
-- DROP TABLE IF EXISTS ct_master.pallet_eod;
-- DROP VIEW  IF EXISTS ct_master.pallet_detail_asof;
-- DROP VIEW  IF EXISTS ct_master.pallet_asof;
