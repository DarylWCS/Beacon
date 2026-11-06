-- object: ct_master.pallet_detail_eod_mv
-- kind: materialized_view
-- min_ch_version: 24.8
-- source: clickhouse/snapshots/pallet_eod.sql
-- Stock pallets only: inventory_type R (reserve) and P (pick). Shipping containers
-- (type S, built by picking and packing) are work in progress and left out (Daryl, 5 Nov 2026).

CREATE MATERIALIZED VIEW IF NOT EXISTS ct_master.pallet_detail_eod_mv
REFRESH EVERY 1 DAY OFFSET 22 HOUR 30 MINUTE SETTINGS refresh_retries = 3
APPEND TO ct_master.pallet_detail_eod
DEFINER = CURRENT_USER SQL SECURITY DEFINER
AS
WITH
    greatest((SELECT max(snapshot_date) FROM ct_master.pallet_detail_eod) + 1,
             (SELECT toDate(min(_commit_ts), 'Africa/Johannesburg') FROM ct_master.vh_scwt_pallet_detail)) AS first_day,
    toDate(now('Africa/Johannesburg')) - 1 AS last_day,
    arrayMap(i -> first_day + i, range(toUInt32(greatest(dateDiff('day', first_day, last_day) + 1, 0)))) AS days
SELECT l.snapshot_date AS snapshot_date,
       h.* EXCEPT (_op, _commitseq, _intentseq, _commit_ts, _captured_at, _ingested_at)
FROM ct_master.vh_scwt_pallet_detail AS h
INNER JOIN (
    SELECT d AS snapshot_date, tenant_id, cpy_cd, facl, whse, pld_seq, pallet_seq, max(_commitseq) AS cs
    FROM (SELECT tenant_id, cpy_cd, facl, whse, pld_seq, pallet_seq, _commitseq, _commit_ts FROM ct_master.vh_scwt_pallet_detail)
    ARRAY JOIN days AS d
    WHERE _commit_ts < toDateTime64(d + 1, 3, 'Africa/Johannesburg')
    GROUP BY snapshot_date, tenant_id, cpy_cd, facl, whse, pld_seq, pallet_seq
) AS l
ON  h.tenant_id = l.tenant_id
AND h.cpy_cd = l.cpy_cd
AND h.facl = l.facl
AND h.whse = l.whse
AND h.pld_seq = l.pld_seq
AND h.pallet_seq = l.pallet_seq
AND h._commitseq = l.cs
WHERE h._op != 'D'
  AND h.inventory_type IN ('R', 'P');
