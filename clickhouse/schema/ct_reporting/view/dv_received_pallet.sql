-- object: ct_reporting.dv_received_pallet
-- kind: view
CREATE OR REPLACE VIEW ct_reporting.dv_received_pallet
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
WITH p AS (
    SELECT
        d.tenant_id                  AS tenant_id,
        d.cpy_cd                     AS cpy_cd,
        d.facl                       AS facl,
        d.whse                       AS whse,
        d.pallet_seq                 AS pallet_seq,
        any(d.pr)                    AS pallet_pr,
        any(d.create_tran)           AS pallet_create_tran,
        min(parseDateTimeBestEffortOrNull(concat(toString(d.create_date), ' ',
            replaceAll(d.create_time, '.', ':'))))  AS pallet_received_ts
    FROM ct_master.scwt_pallet_detail_raw AS d
    WHERE d.pr > 0
      AND d.create_tran IN ('SCWRECV1', 'RST')
    GROUP BY d.tenant_id, d.cpy_cd, d.facl, d.whse, d.pallet_seq
)
SELECT
    p.tenant_id                  AS tenant_id,
    p.cpy_cd                     AS company_code,
    p.facl                       AS facility_code,
    p.whse                       AS warehouse_code,
    p.pallet_pr                  AS receipt_no,
    p.pallet_seq                 AS pallet_seq,
    p.pallet_create_tran         AS create_transaction,
    p.pallet_received_ts         AS received_ts,
    toDate(p.pallet_received_ts) AS received_date,
    h.pr_type                    AS header_receipt_type_code,
    h.from_trader                AS header_from_trader,
    h.delivery_method            AS header_delivery_method,
    h.receive_door               AS header_receive_door,
    h.receive_date               AS header_received_date,
    toUInt8(1)                   AS pallet_count
FROM p
LEFT JOIN ct_master.v_scwt_pr_header AS h
    ON  h.tenant_id = p.tenant_id
    AND h.cpy_cd    = p.cpy_cd
    AND h.facl      = p.facl
    AND h.whse      = p.whse
    AND h.pr        = p.pallet_pr;
