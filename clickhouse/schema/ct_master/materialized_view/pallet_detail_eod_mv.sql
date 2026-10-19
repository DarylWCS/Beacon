-- object: ct_master.pallet_detail_eod_mv
-- kind: materialized_view
-- min_ch_version: 24.8
-- source: clickhouse/snapshots/pallet_eod.sql

CREATE MATERIALIZED VIEW IF NOT EXISTS ct_master.pallet_detail_eod_mv
REFRESH EVERY 1 DAY OFFSET 22 HOUR 30 MINUTE
APPEND TO ct_master.pallet_detail_eod
AS
SELECT toDate(now('Africa/Johannesburg')) - 1 AS snapshot_date,
       h.* EXCEPT (_op, _commitseq, _intentseq, _commit_ts, _captured_at, _ingested_at)
FROM ct_master.vh_scwt_pallet_detail AS h
INNER JOIN (
    SELECT tenant_id, cpy_cd, facl, whse, pld_seq, pallet_seq, max(_commitseq) AS cs
    FROM ct_master.vh_scwt_pallet_detail
    WHERE _commit_ts < toDateTime64(toDate(now('Africa/Johannesburg')), 3, 'Africa/Johannesburg')
    GROUP BY tenant_id, cpy_cd, facl, whse, pld_seq, pallet_seq
) AS l
ON  h.tenant_id = l.tenant_id
AND h.cpy_cd = l.cpy_cd
AND h.facl = l.facl
AND h.whse = l.whse
AND h.pld_seq = l.pld_seq
AND h.pallet_seq = l.pallet_seq
AND h._commitseq = l.cs
WHERE h._commit_ts < toDateTime64(toDate(now('Africa/Johannesburg')), 3, 'Africa/Johannesburg') AND h._op != 'D';
