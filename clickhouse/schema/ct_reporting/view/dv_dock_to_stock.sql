-- object: ct_reporting.dv_dock_to_stock
-- kind: view
-- min_ch_version: 24.4

-- dv_dock_to_stock — one row per completed putaway task (task type P) of a receipt
-- whose header has a truck arrival time. dock_to_stock_minutes = minutes from truck
-- arrival (PR header truck_arrived_date/time) to putaway complete (M-066).
-- Tasks completed before the truck arrived, and 2100+ junk completion dates, are left out
-- (4 Nov 2026, FRD v1.5 step 6).
CREATE OR REPLACE VIEW ct_reporting.dv_dock_to_stock
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    t.tenant_id               AS tenant_id,
    t.cpy_cd                  AS company_code,
    t.task_facl               AS facility_code,
    t.task_whse               AS warehouse_code,
    t.task_id                 AS task_id,
    t.pr                      AS receipt_no,
    t.pallet_seq              AS pallet_seq,
    t.employee_code           AS employee_code,
    h.pr_type                 AS header_receipt_type_code,
    h.from_trader             AS header_from_trader,
    h.delivery_method         AS header_delivery_method,
    parseDateTimeBestEffortOrNull(concat(toString(h.truck_arrived_date), ' ', replaceAll(ifNull(h.truck_arrived_time, ''), '.', ':'))) AS truck_arrived_ts,
    parseDateTimeBestEffortOrNull(concat(toString(t.complete_date), ' ', replaceAll(t.complete_time, '.', ':')))                       AS putaway_completed_ts,
    dateDiff('minute', truck_arrived_ts, putaway_completed_ts) AS dock_to_stock_minutes,
    toUInt8(1)                AS pallet_count
FROM ct_master.v_scwt_task AS t
INNER JOIN ct_master.v_scwt_pr_header AS h
    ON  h.tenant_id = t.tenant_id
    AND h.cpy_cd    = t.cpy_cd
    AND h.facl      = t.task_facl
    AND h.whse      = t.task_whse
    AND h.pr        = t.pr
WHERE t.task_type = 'P'
  AND t.pr > 0
  AND t.complete_date > toDate('1980-01-01')
  AND t.complete_date < toDate('2100-01-01')
  AND h.truck_arrived_date > toDate('1980-01-01')
  AND dateDiff('minute',
        parseDateTimeBestEffortOrNull(concat(toString(h.truck_arrived_date), ' ', replaceAll(ifNull(h.truck_arrived_time, ''), '.', ':'))),
        parseDateTimeBestEffortOrNull(concat(toString(t.complete_date), ' ', replaceAll(t.complete_time, '.', ':')))) >= 0;
