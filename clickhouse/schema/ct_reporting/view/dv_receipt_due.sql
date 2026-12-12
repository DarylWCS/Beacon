-- object: ct_reporting.dv_receipt_due
-- kind: view

CREATE OR REPLACE VIEW ct_reporting.dv_receipt_due
DEFINER = default SQL SECURITY DEFINER
AS
SELECT
    tenant_id, company_code, facility_code, warehouse_code, receipt_no, booking_id, trader_code, status_code,
    scheduled_date, scheduled_ts, arrived_ts, expected_qty, received_qty, planned_pallets, received_pallets, line_count,
    toUInt8(arrived_ts IS NOT NULL) AS is_arrived,
    toUInt8(status_code = 'C') AS is_complete,
    if((arrived_ts IS NULL) OR (scheduled_ts IS NULL), NULL, dateDiff('minute', scheduled_ts, arrived_ts)) AS minutes_late,
    arrival_tolerance_min,
    toUInt8((arrived_ts IS NOT NULL) AND (scheduled_ts IS NOT NULL) AND (arrival_tolerance_min IS NOT NULL) AND (dateDiff('minute', scheduled_ts, arrived_ts) > arrival_tolerance_min)) AS is_late_arrival,
    if(expected_qty > 0, round((100 * (received_qty - expected_qty)) / expected_qty, 1), NULL) AS variance_pct,
    variance_amber_pct,
    variance_red_pct,
    multiIf((status_code != 'C') OR (expected_qty <= 0) OR (variance_red_pct IS NULL), '', abs((100 * (received_qty - expected_qty)) / expected_qty) >= variance_red_pct, 'red', (variance_amber_pct IS NOT NULL) AND (abs((100 * (received_qty - expected_qty)) / expected_qty) >= variance_amber_pct), 'amber', 'green') AS variance_rag,
    1 AS receipt_count
FROM
(
    SELECT
        l.tenant_id AS tenant_id,
        l.company_code AS company_code,
        l.facility_code AS facility_code,
        l.warehouse_code AS warehouse_code,
        l.receipt_no AS receipt_no,
        any(l.header_booking_id) AS booking_id,
        any(l.header_from_trader) AS trader_code,
        any(l.header_status_code) AS status_code,
        any(l.header_scheduled_date) AS scheduled_date,
        any(l.header_scheduled_ts) AS scheduled_ts,
        if(any(l.header_truck_arrived_ts) < toDateTime('1990-01-01 00:00:00'), NULL, any(l.header_truck_arrived_ts)) AS arrived_ts,
        sum(l.expected_qty) AS expected_qty,
        sum(l.received_qty) AS received_qty,
        sum(l.planned_pallets) AS planned_pallets,
        sum(l.received_pallets_calc) AS received_pallets,
        count() AS line_count,
        coalesce(
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(l.tenant_id, l.company_code, l.facility_code, l.warehouse_code, '', 'arrival_tolerance_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(l.tenant_id, '', l.facility_code, l.warehouse_code, '', 'arrival_tolerance_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(l.tenant_id, l.company_code, l.facility_code, '', '', 'arrival_tolerance_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(l.tenant_id, '', l.facility_code, '', '', 'arrival_tolerance_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(l.tenant_id, l.company_code, '', '', '', 'arrival_tolerance_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(l.tenant_id, '', '', '', '', 'arrival_tolerance_min'))) AS arrival_tolerance_min,
        coalesce(
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(l.tenant_id, l.company_code, l.facility_code, l.warehouse_code, '', 'receipt_variance_amber_pct')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(l.tenant_id, '', l.facility_code, l.warehouse_code, '', 'receipt_variance_amber_pct')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(l.tenant_id, l.company_code, l.facility_code, '', '', 'receipt_variance_amber_pct')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(l.tenant_id, '', l.facility_code, '', '', 'receipt_variance_amber_pct')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(l.tenant_id, l.company_code, '', '', '', 'receipt_variance_amber_pct')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(l.tenant_id, '', '', '', '', 'receipt_variance_amber_pct'))) AS variance_amber_pct,
        coalesce(
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(l.tenant_id, l.company_code, l.facility_code, l.warehouse_code, '', 'receipt_variance_red_pct')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(l.tenant_id, '', l.facility_code, l.warehouse_code, '', 'receipt_variance_red_pct')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(l.tenant_id, l.company_code, l.facility_code, '', '', 'receipt_variance_red_pct')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(l.tenant_id, '', l.facility_code, '', '', 'receipt_variance_red_pct')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(l.tenant_id, l.company_code, '', '', '', 'receipt_variance_red_pct')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(l.tenant_id, '', '', '', '', 'receipt_variance_red_pct'))) AS variance_red_pct
    FROM ct_reporting.dv_receipt_line AS l
    GROUP BY l.tenant_id, l.company_code, l.facility_code, l.warehouse_code, l.receipt_no
);
