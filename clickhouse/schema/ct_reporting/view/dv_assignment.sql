-- object: ct_reporting.dv_assignment
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

-- dv_assignment — one row per pick assignment (scwt_assign_header grain).
-- The picking family: M-001/044 shippers, M-074 lines, M-014 cube, and the
-- hours denominator for M-002/074/075 (actual_minutes is minutes, Daryl 4 Oct).
-- Quantities are already in ship packs. completed_ts is assign_date + end_time;
-- when end_time is earlier than start_time the assignment ended after midnight,
-- so completed_ts moves to the next day (4 Nov 2026).
-- Filter in the measure on work_type / status_code once the pick codes are
-- confirmed; nothing is filtered here.
CREATE OR REPLACE VIEW ct_reporting.dv_assignment
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    t.tenant_id                  AS tenant_id,
    t.cpy_cd                     AS company_code,
    t.facl                       AS facility_code,
    t.whse                       AS warehouse_code,
    t.assignment                 AS assignment_id,
    t.work_type                  AS work_type,
    t.assign_stat                AS status_code,
    t.whse_sect                  AS section_code,
    t.whse_dept                  AS department_code,
    t.shift                      AS shift_code,
    t.employee_code              AS employee_code,
    dictGet('ct_reporting.employee_dict', 'employee_name',
            tuple(t.tenant_id, t.cpy_cd, t.employee_code)) AS employee_name,
    t.customer_code              AS customer_code,
    t.order_type                 AS order_type,
    t.route                      AS route,
    t.pick_release               AS pick_release,
    t.ship_date                  AS ship_date,

    -- additive numbers (ship packs, lines, containers, cube, minutes)
    t.case_qty                   AS case_qty,
    t.line_qty                   AS line_qty,
    t.cntr_qty                   AS container_qty,
    t.pack_cube                  AS pack_cube,
    t.pack_weight                AS pack_weight,
    t.actual_time                AS actual_minutes,
    t.standard_time              AS standard_minutes,
    1                            AS assignment_count,
    toUInt8(t.end_time IS NOT NULL AND t.end_time != '')   AS is_complete,

    -- timestamps
    t.assign_date                AS assign_date,
    parseDateTimeBestEffortOrNull(concat(toString(t.assign_date), ' ',
        replaceAll(ifNull(t.start_time, ''), '.', ':')))   AS started_ts,
    if(parseDateTimeBestEffortOrNull(concat(toString(t.assign_date), ' ',
            replaceAll(ifNull(t.end_time, ''), '.', ':')))
          < parseDateTimeBestEffortOrNull(concat(toString(t.assign_date), ' ',
            replaceAll(ifNull(t.start_time, ''), '.', ':'))),
        addDays(parseDateTimeBestEffortOrNull(concat(toString(t.assign_date), ' ',
            replaceAll(ifNull(t.end_time, ''), '.', ':'))), 1),
        parseDateTimeBestEffortOrNull(concat(toString(t.assign_date), ' ',
        replaceAll(ifNull(t.end_time, ''), '.', ':'))))                                              AS completed_ts,
    parseDateTimeBestEffortOrNull(concat(toString(t.maint_date), ' ',
        replaceAll(t.maint_time, '.', ':')))               AS as_at
FROM ct_master.v_scwt_assign_header AS t;
