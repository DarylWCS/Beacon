-- object: ct_reporting.dv_task
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

-- dv_task — one row per task. The view behind the task and picking cards.
-- Timestamps assembled from CSnx date+time pairs; NULL when the source pair
-- is empty. is_complete uses the completion date (a task never completed
-- carries an empty date, which imports as the Date epoch) — confirm against
-- task_status codes in scct_validvaldsc when those are documented.
CREATE OR REPLACE VIEW ct_reporting.dv_task
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    t.tenant_id                  AS tenant_id,
    t.cpy_cd                     AS company_code,
    t.task_facl                  AS facility_code,
    t.task_whse                  AS warehouse_code,
    t.task_id                    AS task_id,
    t.assignment                 AS assignment_id,
    t.whse_dept                  AS department_code,

    -- labelled attributes: code and description as separate columns
    t.task_type                  AS task_type_code,
    dictGet('ct_reporting.task_type_dict', 'task_desc',
            tuple(t.tenant_id, t.cpy_cd, t.task_facl, t.task_whse,
                  t.task_type))  AS task_type_description,
    t.task_status                AS task_status_code,
    t.employee_code              AS employee_code,
    dictGet('ct_reporting.employee_dict', 'employee_name',
            tuple(t.tenant_id, t.cpy_cd, t.employee_code)) AS employee_name,
    t.item_owner                 AS item_owner,
    t.item_code                  AS item_code,
    dictGet('ct_reporting.item_dict', 'item_desc',
            tuple(t.tenant_id, t.cpy_cd, t.item_owner,
                  t.item_code))  AS item_description,
    t.from_location              AS from_location,
    t.to_location                AS to_location,

    -- additive numbers only; task_count makes every card a sum of a column
    t.pallet_qty                 AS pallet_qty,
    1                            AS task_count,

    -- flags as UInt8 so percentage-complete is sum(is_complete)/sum(task_count)
    -- CSnx writes 1980-01-01 for "no date" (1970-01-01 is an unset date clamped on load)
    toUInt8(t.complete_date >  toDate('1980-01-01')) AS is_complete,
    toUInt8(t.complete_date <= toDate('1980-01-01')) AS is_open,

    -- assembled timestamps (NULL-safe); date parts kept for grouping
    t.create_date                AS created_date,
    parseDateTimeBestEffortOrNull(concat(toString(t.create_date), ' ',
        replaceAll(t.create_time, '.', ':')))        AS created_ts,
    parseDateTimeBestEffortOrNull(concat(toString(t.start_date), ' ',
        replaceAll(t.start_time, '.', ':')))         AS started_ts,
    parseDateTimeBestEffortOrNull(concat(toString(t.complete_date), ' ',
        replaceAll(t.complete_time, '.', ':')))      AS completed_ts,

    -- duration with its unit in the name; NULL until both ends exist
    dateDiff('minute',
        parseDateTimeBestEffortOrNull(concat(toString(t.create_date), ' ',
            replaceAll(t.create_time, '.', ':'))),
        parseDateTimeBestEffortOrNull(concat(toString(t.complete_date), ' ',
            replaceAll(t.complete_time, '.', ':')))) AS cycle_time_minutes,

    -- LMS times exposed verbatim — the CSnx unit (seconds vs hundredths of a
    -- minute) is unconfirmed, so no _minutes suffix is claimed yet
    t.total_act_time             AS total_act_time,
    t.total_std_time             AS total_std_time,

    -- currency of the row itself
    parseDateTimeBestEffortOrNull(concat(toString(t.maint_date), ' ',
        replaceAll(t.maint_time, '.', ':')))         AS as_at
FROM ct_master.v_scwt_task AS t;
