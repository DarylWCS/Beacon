-- object: ct_metric.agg_putaway_by_receipt
-- kind: table
-- CSNX-15375 (5 Nov 2026). Putaway by receipt (PR), filled every hour by
-- ct_metric.agg_putaway_by_receipt_mv from ct_reporting.dv_putaway_pallet.
CREATE TABLE IF NOT EXISTS ct_metric.agg_putaway_by_receipt
(
    tenant_id                UInt16,
    company_code             String,
    facility_code            String,
    warehouse_code           String,
    receipt_no               Int32,
    header_receipt_type_code String,
    header_from_trader       String,
    truck_arrived_ts         Nullable(DateTime),
    pallets_received         UInt64,
    pallets_put_away         UInt64,
    pallets_in_progress      UInt64,
    units_put_away           Int64,
    first_putaway_created_ts Nullable(DateTime),
    first_put_away_ts        Nullable(DateTime),
    last_put_away_ts         Nullable(DateTime),
    std_minutes              Decimal(38, 4),
    is_fully_put_away        UInt8
)
ENGINE = MergeTree
ORDER BY (tenant_id, company_code, facility_code, warehouse_code, receipt_no);
