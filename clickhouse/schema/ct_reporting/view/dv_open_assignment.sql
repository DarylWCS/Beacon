-- object: ct_reporting.dv_open_assignment
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

-- dv_open_assignment -- one row per assignment not yet complete (status U unstarted,
-- A started). work_type is trimmed; SLT is selection picking. DYN assignments stay at A
-- in CSnx, so a picking question filters work_type = 'SLT'.
CREATE OR REPLACE VIEW ct_reporting.dv_open_assignment
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    a.tenant_id                  AS tenant_id,
    a.company_code               AS company_code,
    a.facility_code              AS facility_code,
    a.warehouse_code             AS warehouse_code,
    a.assignment_id              AS assignment_id,
    trimRight(a.work_type)       AS work_type,
    a.status_code                AS status_code,
    toUInt8(a.status_code = 'A') AS is_started,
    a.section_code               AS section_code,
    a.employee_code              AS employee_code,
    a.ship_date                  AS ship_date,
    a.route                      AS route,
    a.case_qty                   AS case_qty,
    a.line_qty                   AS line_qty,
    a.standard_minutes           AS standard_minutes,
    a.assign_date                AS assign_date,
    a.started_ts                 AS started_ts,
    1                            AS assignment_count
FROM ct_reporting.dv_assignment AS a
WHERE a.status_code IN ('U', 'A');
