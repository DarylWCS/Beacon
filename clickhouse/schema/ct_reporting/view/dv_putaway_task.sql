-- object: ct_reporting.dv_putaway_task
-- kind: view
-- 9 Nov 2026 (Inbound dashboard by to area). One row per task in a putaway chain:
-- the P task and every task that follows it through pre_task_id (P&D drop, store, etc.).
-- Each task carries its root P task and the chain's final to area, so task counts can be
-- grouped by the storage area the pallet ends up in (final_to_area), not only by the task's own to_area.
-- Deleted tasks (status D) are left out. Chain rules match dv_putaway_pallet.
-- is_complete = status C with a real completion date (after 1980-01-01, before 2100-01-01).
CREATE OR REPLACE VIEW ct_reporting.dv_putaway_task
DEFINER = default SQL SECURITY DEFINER AS
WITH RECURSIVE
chain AS (
    SELECT tenant_id, cpy_cd, task_facl, task_whse, task_id AS root_task_id, task_id, task_type, task_status, employee_code, whse_dept,
           trim(from_area) AS from_area, trim(to_area) AS to_area, from_location, to_location,
           create_date, create_time, start_date, start_time, complete_date, complete_time,
           toUInt32(1) AS lvl
    FROM ct_master.v_scwt_task
    WHERE task_type = 'P' AND task_status != 'D'
    UNION ALL
    SELECT c.tenant_id, c.cpy_cd, c.task_facl, c.task_whse, chain.root_task_id, c.task_id, c.task_type, c.task_status, c.employee_code, c.whse_dept,
           trim(c.from_area), trim(c.to_area), c.from_location, c.to_location,
           c.create_date, c.create_time, c.start_date, c.start_time, c.complete_date, c.complete_time,
           chain.lvl + 1
    FROM ct_master.v_scwt_task AS c
    INNER JOIN chain
        ON  c.tenant_id = chain.tenant_id
        AND c.cpy_cd = chain.cpy_cd
        AND c.task_facl = chain.task_facl
        AND c.pre_task_id = chain.task_id
    WHERE chain.lvl < 20
),
fin AS (
    SELECT tenant_id, cpy_cd, task_facl, root_task_id,
           argMaxIf(to_area, tuple(lvl, task_id), task_status != 'D') AS final_to_area,
           argMaxIf(to_location, tuple(lvl, task_id), task_status != 'D') AS final_to_location
    FROM chain
    GROUP BY tenant_id, cpy_cd, task_facl, root_task_id
)
SELECT
    t.tenant_id AS tenant_id,
    t.cpy_cd AS company_code,
    t.task_facl AS facility_code,
    t.task_whse AS warehouse_code,
    t.root_task_id AS root_task_id,
    t.task_id AS task_id,
    t.lvl AS chain_level,
    t.task_type AS task_type_code,
    t.task_status AS task_status_code,
    t.employee_code AS employee_code,
    t.whse_dept AS department_code,
    t.from_area AS from_area,
    t.to_area AS to_area,
    t.from_location AS from_location,
    t.to_location AS to_location,
    fin.final_to_area AS final_to_area,
    fin.final_to_location AS final_to_location,
    t.create_date AS created_date,
    parseDateTimeBestEffortOrNull(concat(toString(t.create_date), ' ', replaceAll(t.create_time, '.', ':'))) AS created_ts,
    if(t.start_date > toDate('1980-01-01') AND t.start_date < toDate('2100-01-01'),
       parseDateTimeBestEffortOrNull(concat(toString(t.start_date), ' ', replaceAll(t.start_time, '.', ':'))), NULL) AS started_ts,
    if(t.task_status = 'C' AND t.complete_date > toDate('1980-01-01') AND t.complete_date < toDate('2100-01-01'),
       parseDateTimeBestEffortOrNull(concat(toString(t.complete_date), ' ', replaceAll(t.complete_time, '.', ':'))), NULL) AS completed_ts,
    toUInt8(t.task_status = 'C' AND t.complete_date > toDate('1980-01-01') AND t.complete_date < toDate('2100-01-01')) AS is_complete,
    toUInt8(1) AS task_count
FROM chain AS t
INNER JOIN fin
    ON  fin.tenant_id = t.tenant_id
    AND fin.cpy_cd = t.cpy_cd
    AND fin.task_facl = t.task_facl
    AND fin.root_task_id = t.root_task_id
WHERE t.task_status != 'D';
