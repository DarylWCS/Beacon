-- object: ct_metric.agg_putaway_by_receipt_mv
-- kind: materialized_view
-- CSNX-15375 (5 Nov 2026). Rebuilds ct_metric.agg_putaway_by_receipt every hour.
CREATE MATERIALIZED VIEW IF NOT EXISTS ct_metric.agg_putaway_by_receipt_mv
REFRESH EVERY 1 HOUR RANDOMIZE FOR 5 MINUTE SETTINGS refresh_retries = 3
TO ct_metric.agg_putaway_by_receipt
DEFINER = CURRENT_USER SQL SECURITY DEFINER
AS
SELECT
    tenant_id,
    company_code,
    facility_code,
    warehouse_code,
    receipt_no,
    any(header_receipt_type_code) AS header_receipt_type_code,
    any(header_from_trader) AS header_from_trader,
    any(truck_arrived_ts) AS truck_arrived_ts,
    count() AS pallets_received,
    countIf(is_put_away = 1) AS pallets_put_away,
    countIf(is_put_away = 0) AS pallets_in_progress,
    toInt64(sumIf(units, is_put_away = 1)) AS units_put_away,
    min(putaway_created_ts) AS first_putaway_created_ts,
    minIf(put_away_ts, is_put_away = 1) AS first_put_away_ts,
    maxIf(put_away_ts, is_put_away = 1) AS last_put_away_ts,
    toDecimal128(sum(std_minutes), 4) AS std_minutes,
    toUInt8(countIf(is_put_away = 0) = 0) AS is_fully_put_away
FROM ct_reporting.dv_putaway_pallet
WHERE receipt_no > 0
GROUP BY tenant_id, company_code, facility_code, warehouse_code, receipt_no;
