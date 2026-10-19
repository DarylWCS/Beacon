-- object: ct_master.pallet_detail_eod
-- kind: table
-- source: clickhouse/snapshots/pallet_eod.sql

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
