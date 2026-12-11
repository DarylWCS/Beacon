-- object: ct_reporting.dv_receipt_stage
-- kind: view
-- 11 Dec 2026 (Daryl). One row per receipt with its inbound stage and its putaway pallets,
-- for the dashboard stage metrics (receipts received, receipts put away, pallets awaiting
-- put away, pallets put away, pallets put away %).
-- dv_receipt_due joined to dv_putaway_by_receipt. Same rules as the Warehouse Dashboard
-- inbound stages card:
--   deleted      status D
--   arrived      status A, B, P
--   received     status R, or status C or S with pallets still being put away
--   put_away     status C or S with no pallets still being put away
--   not_arrived  every other status
-- pallets_put_away = pallets whose whole putaway chain is complete, on status R, C, S receipts.
-- pallets_awaiting_putaway = planned pallets less pallets put away, and never less than the
-- pallets with a putaway chain still open, on status R, C, S receipts.
CREATE OR REPLACE VIEW ct_reporting.dv_receipt_stage
DEFINER = default SQL SECURITY DEFINER AS
SELECT
    d.tenant_id AS tenant_id,
    d.company_code AS company_code,
    d.facility_code AS facility_code,
    d.warehouse_code AS warehouse_code,
    d.receipt_no AS receipt_no,
    d.trader_code AS trader_code,
    d.status_code AS status_code,
    d.scheduled_date AS scheduled_date,
    d.planned_pallets AS planned_pallets,
    toFloat64(ifNull(p.pallets_put_away, 0)) AS putaway_pallets_done,
    toFloat64(ifNull(p.pallets_in_progress, 0)) AS putaway_pallets_open,
    multiIf(d.status_code = 'D', 'deleted',
            d.status_code IN ('A', 'B', 'P'), 'arrived',
            d.status_code = 'R', 'received',
            d.status_code IN ('C', 'S') AND putaway_pallets_open > 0, 'received',
            d.status_code IN ('C', 'S'), 'put_away',
            'not_arrived') AS inbound_stage,
    if(d.status_code IN ('R', 'C', 'S'), putaway_pallets_done, 0) AS pallets_put_away,
    if(d.status_code IN ('R', 'C', 'S'), greatest(d.planned_pallets - putaway_pallets_done, putaway_pallets_open), 0) AS pallets_awaiting_putaway,
    toUInt8(1) AS receipt_count
FROM ct_reporting.dv_receipt_due AS d
LEFT JOIN ct_reporting.dv_putaway_by_receipt AS p
    ON p.tenant_id = d.tenant_id AND p.company_code = d.company_code AND p.facility_code = d.facility_code
   AND p.warehouse_code = d.warehouse_code AND p.receipt_no = d.receipt_no;
