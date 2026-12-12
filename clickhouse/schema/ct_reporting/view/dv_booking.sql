-- object: ct_reporting.dv_booking
-- kind: view

CREATE OR REPLACE VIEW ct_reporting.dv_booking
DEFINER = default SQL SECURITY DEFINER
AS
SELECT
    t.tenant_id AS tenant_id,
    t.cpy_cd AS company_code,
    t.facl AS facility_code,
    t.whse AS warehouse_code,
    t.booking_id AS booking_id,
    t.trader_code AS trader_code,
    t.trader_type AS trader_type_code,
    t.trader_name AS trader_name,
    t.schedule_date AS scheduled_date,
    parseDateTimeBestEffortOrNull(concat(toString(t.schedule_date), ' ', replaceAll(ifNull(t.schedule_time, ''), '.', ':'))) AS scheduled_ts,
    parseDateTimeBestEffortOrNull(concat(toString(t.truck_arrive_date), ' ', replaceAll(ifNull(t.truck_arrive_time, ''), '.', ':'))) AS truck_arrived_ts,
    t.total_prs AS planned_receipts,
    t.total_pallets AS planned_pallets,
    1 AS booking_count,
    toUInt8((t.truck_arrive_date IS NOT NULL) AND (t.truck_arrive_date > toDate('1980-01-01'))) AS is_arrived,
    toUInt8((t.truck_arrive_date > toDate('1980-01-01')) AND ((dateDiff('minute', parseDateTimeBestEffortOrNull(concat(toString(t.schedule_date), ' ', replaceAll(ifNull(t.schedule_time, ''), '.', ':'))), parseDateTimeBestEffortOrNull(concat(toString(t.truck_arrive_date), ' ', replaceAll(ifNull(t.truck_arrive_time, ''), '.', ':'))))) <= coalesce(
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, t.cpy_cd, t.facl, t.whse, '', 'arrival_tolerance_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, '', t.facl, t.whse, '', 'arrival_tolerance_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, t.cpy_cd, t.facl, '', '', 'arrival_tolerance_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, '', t.facl, '', '', 'arrival_tolerance_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, t.cpy_cd, '', '', '', 'arrival_tolerance_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, '', '', '', '', 'arrival_tolerance_min')),
        30))) AS is_on_time,
    parseDateTimeBestEffortOrNull(concat(toString(t.maint_date), ' ', replaceAll(t.maint_time, '.', ':'))) AS as_at
FROM ct_master.v_scwt_booking AS t;

CREATE OR REPLACE VIEW ct_reporting.dv_putaway_backlog
DEFINER = default SQL SECURITY DEFINER
AS
SELECT
    t.tenant_id AS tenant_id,
    t.company_code AS company_code,
    t.facility_code AS facility_code,
    t.warehouse_code AS warehouse_code,
    t.task_id AS task_id,
    t.task_status_code AS task_status_code,
    t.item_owner AS item_owner,
    t.item_code AS item_code,
    t.from_location AS from_location,
    t.to_location AS to_location,
    t.employee_code AS employee_code,
    t.created_ts AS created_ts,
    t.started_ts AS started_ts,
    t.pallet_qty AS pallet_qty,
    coalesce(
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, t.company_code, t.facility_code, t.warehouse_code, '', 'putaway_age_amber_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, '', t.facility_code, t.warehouse_code, '', 'putaway_age_amber_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, t.company_code, t.facility_code, '', '', 'putaway_age_amber_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, '', t.facility_code, '', '', 'putaway_age_amber_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, t.company_code, '', '', '', 'putaway_age_amber_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, '', '', '', '', 'putaway_age_amber_min'))) AS age_amber_min,
    coalesce(
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, t.company_code, t.facility_code, t.warehouse_code, '', 'putaway_age_red_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, '', t.facility_code, t.warehouse_code, '', 'putaway_age_red_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, t.company_code, t.facility_code, '', '', 'putaway_age_red_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, '', t.facility_code, '', '', 'putaway_age_red_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, t.company_code, '', '', '', 'putaway_age_red_min')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, '', '', '', '', 'putaway_age_red_min'))) AS age_red_min,
    coalesce(
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, t.company_code, t.facility_code, t.warehouse_code, '', 'putaway_backlog_amber')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, '', t.facility_code, t.warehouse_code, '', 'putaway_backlog_amber')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, t.company_code, t.facility_code, '', '', 'putaway_backlog_amber')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, '', t.facility_code, '', '', 'putaway_backlog_amber')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, t.company_code, '', '', '', 'putaway_backlog_amber')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, '', '', '', '', 'putaway_backlog_amber'))) AS backlog_amber_pallets,
    coalesce(
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, t.company_code, t.facility_code, t.warehouse_code, '', 'putaway_backlog_red')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, '', t.facility_code, t.warehouse_code, '', 'putaway_backlog_red')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, t.company_code, t.facility_code, '', '', 'putaway_backlog_red')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, '', t.facility_code, '', '', 'putaway_backlog_red')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, t.company_code, '', '', '', 'putaway_backlog_red')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, '', '', '', '', 'putaway_backlog_red'))) AS backlog_red_pallets,
    1 AS task_count
FROM ct_reporting.dv_task AS t
WHERE (t.task_type_code = 'P') AND (t.is_open = 1);
