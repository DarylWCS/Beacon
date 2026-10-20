-- object: ct_reporting.dv_labour_session
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

-- dv_labour_session — one row per employee activity session (sign-on to
-- sign-off). The person-hours denominator behind every rate measure.
-- percent_eff is deliberately NOT exposed: it is a stored ratio, and rule C5
-- says ratios are re-derived from components at the chosen window —
-- sum(standard_minutes) / sum(actual_minutes) at the card.
CREATE OR REPLACE VIEW ct_reporting.dv_labour_session
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    t.tenant_id                  AS tenant_id,
    t.cpy_cd                     AS company_code,
    t.facl                       AS facility_code,
    t.whse                       AS warehouse_code,
    t.activity_id                AS session_id,
    t.employee_code              AS employee_code,
    dictGet('ct_reporting.employee_dict', 'employee_name',
            tuple(t.tenant_id, t.cpy_cd, t.employee_code)) AS employee_name,
    t.employee_dept              AS department_code,
    t.shift                      AS shift_code,
    t.shift_date                 AS shift_date,
    parseDateTimeBestEffortOrNull(concat(toString(t.start_date), ' ',
        replaceAll(t.start_time, '.', ':')))         AS started_ts,
    parseDateTimeBestEffortOrNull(concat(toString(t.end_date), ' ',
        replaceAll(t.end_time, '.', ':')))           AS ended_ts,
    -- additive minutes — every labour rate is a division of two sums
    t.paid_minutes               AS paid_minutes,
    t.standard_minutes           AS standard_minutes,
    t.actual_minutes             AS actual_minutes,
    t.delay_minutes              AS delay_minutes,
    1                            AS session_count
FROM ct_master.v_scwt_employee_act AS t;
