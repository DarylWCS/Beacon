-- object: ct_reporting.dv_putaway_by_receipt
-- kind: view

CREATE OR REPLACE VIEW ct_reporting.dv_putaway_by_receipt
DEFINER = default SQL SECURITY DEFINER
AS
SELECT
    r.*,
    if((r.is_fully_put_away = 1) AND (r.truck_arrived_ts IS NOT NULL) AND (r.last_put_away_ts >= r.truck_arrived_ts), dateDiff('minute', r.truck_arrived_ts, r.last_put_away_ts), NULL) AS turnaround_minutes,
    coalesce(
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(r.tenant_id, r.company_code, r.facility_code, r.warehouse_code, '', 'receipt_turnaround_target_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(r.tenant_id, '', r.facility_code, r.warehouse_code, '', 'receipt_turnaround_target_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(r.tenant_id, r.company_code, r.facility_code, '', '', 'receipt_turnaround_target_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(r.tenant_id, '', r.facility_code, '', '', 'receipt_turnaround_target_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(r.tenant_id, r.company_code, '', '', '', 'receipt_turnaround_target_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(r.tenant_id, '', '', '', '', 'receipt_turnaround_target_min'))) AS turnaround_target_min,
    toUInt8(turnaround_minutes IS NOT NULL) AS is_turned_around,
    if((turnaround_minutes IS NULL) OR (turnaround_target_min IS NULL), NULL, toUInt8(turnaround_minutes <= turnaround_target_min)) AS is_on_time,
    toUInt8(1) AS receipt_count
FROM ct_metric.agg_putaway_by_receipt AS r;
