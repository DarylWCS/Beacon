-- object: ct_reporting.dv_dock_to_stock
-- kind: view
-- M-066 Dock to Stock. One row per pallet put away from a receipt with a truck arrival.
-- CSNX-15375 (5 Nov 2026): putaway_completed_ts is now when the LAST task in the pallet's
-- task chain completed (P, then P&D, store...), not when the P task completed.
-- Reads ct_reporting.dv_putaway_pallet.
-- 9 Nov 2026 (Inbound dashboard by to area): added final_to_area and final_to_location so the
-- M-066 measures can break down by the storage area the pallet ended up in.
CREATE OR REPLACE VIEW ct_reporting.dv_dock_to_stock
DEFINER = default SQL SECURITY DEFINER AS
SELECT
    tenant_id,
    company_code,
    facility_code,
    warehouse_code,
    task_id,
    receipt_no,
    pallet_seq,
    employee_code,
    header_receipt_type_code,
    header_from_trader,
    header_delivery_method,
    truck_arrived_ts,
    put_away_ts AS putaway_completed_ts,
    dock_to_stock_minutes,
    pallet_count,
    final_to_area,
    final_to_location
FROM ct_reporting.dv_putaway_pallet
WHERE is_put_away = 1
  AND receipt_no > 0
  AND dock_to_stock_minutes IS NOT NULL;
