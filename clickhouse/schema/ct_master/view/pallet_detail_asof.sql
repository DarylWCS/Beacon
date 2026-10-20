-- object: ct_master.pallet_detail_asof
-- kind: view
-- source: clickhouse/snapshots/pallet_eod.sql

CREATE OR REPLACE VIEW ct_master.pallet_detail_asof AS
SELECT h.* EXCEPT (_op, _commitseq, _intentseq, _commit_ts, _captured_at, _ingested_at)
FROM ct_master.vh_scwt_pallet_detail AS h
INNER JOIN (
    -- each key's latest version before the cutoff, from the narrow columns only
    SELECT tenant_id, cpy_cd, facl, whse, pld_seq, pallet_seq, max(_commitseq) AS cs
    FROM ct_master.vh_scwt_pallet_detail
    WHERE _commit_ts < {cutoff:DateTime64(3)}
    GROUP BY tenant_id, cpy_cd, facl, whse, pld_seq, pallet_seq
) AS l
ON  h.tenant_id = l.tenant_id
AND h.cpy_cd = l.cpy_cd
AND h.facl = l.facl
AND h.whse = l.whse
AND h.pld_seq = l.pld_seq
AND h.pallet_seq = l.pallet_seq
AND h._commitseq = l.cs
WHERE h._commit_ts < {cutoff:DateTime64(3)} AND h._op != 'D'
LIMIT 1 BY h.tenant_id, h.cpy_cd, h.facl, h.whse, h.pld_seq, h.pallet_seq;
