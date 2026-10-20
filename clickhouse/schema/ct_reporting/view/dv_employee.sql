-- object: ct_reporting.dv_employee
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

-- dv_employee — one row per employee (scwt_employee grain; the slim
-- ct_master.employee table is one row per employee per site).
CREATE OR REPLACE VIEW ct_reporting.dv_employee
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    t.tenant_id                  AS tenant_id,
    t.cpy_cd                     AS company_code,
    t.facl                       AS facility_code,
    t.whse                       AS warehouse_code,
    t.employee_code              AS employee_code,
    t.employee_name              AS employee_name,
    t.emp_dept                   AS department_code,
    t.supervisor_code            AS supervisor_code,
    dictGet('ct_reporting.employee_dict', 'employee_name',
            tuple(t.tenant_id, t.cpy_cd, t.supervisor_code)) AS supervisor_name,
    t.emp_status                 AS employee_status_code,
    t.curr_shift                 AS current_shift_code,
    t.full_or_part               AS full_or_part_time
FROM ct_master.v_scwt_employee AS t;
