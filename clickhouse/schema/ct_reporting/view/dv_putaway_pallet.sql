-- object: ct_reporting.dv_putaway_pallet
-- kind: view
-- CSNX-15375 (5 Nov 2026). One row per pallet put away from a receipt.
-- A pallet starts with a putaway task (task_type 'P'). It may then go through more tasks
-- (P&D drop, store, etc.); each next task has pre_task_id = the previous task_id.
-- Some warehouses have no P&D, so the chain can be the P task alone.
-- The pallet is put away only when every task in its chain is complete.
-- Deleted tasks (status D) are left out. A chain whose last task was deleted counts as
-- put away at the time of its last completed task (Daryl, 5 Nov 2026).
-- Completion dates before 1980-01-02 or from 2100 (DB2 9999-12-31) mean no date; such a task counts as open.
-- put_away_ts = completion time of the last completed task in the chain.
-- employee_code = who completed that last task; putaway_employee_code = who did the P task.
-- Task actual minutes are not used: drivers move several pallets at once (Daryl, 5 Nov 2026).
-- 9 Nov 2026 (Inbound dashboard by to area): added final_task_id, final_to_area, final_to_location
-- (the last non-deleted task in the chain; the P task's own to_area is the P&D area, the last
-- task's to_area is the storage area), door_minutes (P task created to P task completed =
-- time the pallet sat on the door) and is_on_door (P task not yet completed, so the pallet is still on the door).
-- 9 Nov 2026 (penalty box card): is_penalty_box = the P task's to location is a penalty box (location type 51):
-- slotting found no putaway slot. default_reason_code = the default reason printed on the pallet label (Z on all penalty box tasks seen).
CREATE OR REPLACE VIEW ct_reporting.dv_putaway_pallet
DEFINER = default SQL SECURITY DEFINER AS
WITH RECURSIVE
chain AS (
    SELECT tenant_id, cpy_cd, task_facl, task_id AS root_task_id, task_id, task_status, employee_code,
           total_std_time,
           trim(to_area) AS to_area, to_location,
           parseDateTimeBestEffortOrNull(concat(toString(complete_date), ' ', replaceAll(complete_time, '.', ':'))) AS done_ts,
           toUInt8(complete_date > toDate('1980-01-01') AND complete_date < toDate('2100-01-01')) AS has_done,
           toUInt32(1) AS lvl
    FROM ct_master.v_scwt_task
    WHERE task_type = 'P' AND task_status != 'D'
    UNION ALL
    SELECT c.tenant_id, c.cpy_cd, c.task_facl, chain.root_task_id, c.task_id, c.task_status, c.employee_code,
           c.total_std_time,
           trim(c.to_area), c.to_location,
           parseDateTimeBestEffortOrNull(concat(toString(c.complete_date), ' ', replaceAll(c.complete_time, '.', ':'))),
           toUInt8(c.complete_date > toDate('1980-01-01') AND c.complete_date < toDate('2100-01-01')),
           chain.lvl + 1
    FROM ct_master.v_scwt_task AS c
    INNER JOIN chain
        ON  c.tenant_id = chain.tenant_id
        AND c.cpy_cd = chain.cpy_cd
        AND c.task_facl = chain.task_facl
        AND c.pre_task_id = chain.task_id
    WHERE chain.lvl < 20
),
ch AS (
    SELECT tenant_id, cpy_cd, task_facl, root_task_id,
           countIf(task_status != 'D') AS chain_tasks,
           countIf(task_status != 'D' AND NOT (task_status = 'C' AND has_done = 1)) AS open_tasks,
           maxIf(done_ts, task_status = 'C' AND has_done = 1) AS last_done_ts,
           argMaxIf(employee_code, tuple(lvl, done_ts), task_status = 'C' AND has_done = 1) AS final_employee_code,
           argMaxIf(task_id, tuple(lvl, task_id), task_status != 'D') AS final_task_id,
           argMaxIf(to_area, tuple(lvl, task_id), task_status != 'D') AS final_to_area,
           argMaxIf(to_location, tuple(lvl, task_id), task_status != 'D') AS final_to_location,
           sumIf(total_std_time, task_status != 'D') AS std_minutes
    FROM chain
    GROUP BY tenant_id, cpy_cd, task_facl, root_task_id
),
h AS (
    SELECT tenant_id, cpy_cd, facl, whse, pr,
           any(pr_type) AS h_receipt_type,
           any(from_trader) AS h_from_trader,
           any(delivery_method) AS h_delivery_method,
           any(truck_arrived_date) AS h_arrived_date,
           any(parseDateTimeBestEffortOrNull(concat(toString(truck_arrived_date), ' ', replaceAll(ifNull(truck_arrived_time, ''), '.', ':')))) AS h_arrived_ts
    FROM ct_master.v_scwt_pr_header
    GROUP BY tenant_id, cpy_cd, facl, whse, pr
)
SELECT
    p.tenant_id AS tenant_id,
    p.cpy_cd AS company_code,
    p.task_facl AS facility_code,
    p.task_whse AS warehouse_code,
    p.pr AS receipt_no,
    p.task_id AS task_id,
    p.pallet_seq AS pallet_seq,
    p.whse_dept AS department_code,
    p.employee_code AS putaway_employee_code,
    ch.final_employee_code AS employee_code,
    ifNull(h.h_receipt_type, '') AS header_receipt_type_code,
    ifNull(h.h_from_trader, '') AS header_from_trader,
    ifNull(h.h_delivery_method, '') AS header_delivery_method,
    toInt64(p.pallet_qty) AS units,
    toUInt32(ch.chain_tasks) AS chain_tasks,
    toUInt32(ch.open_tasks) AS open_tasks,
    toUInt8(ch.open_tasks = 0) AS is_put_away,
    parseDateTimeBestEffortOrNull(concat(toString(p.create_date), ' ', replaceAll(p.create_time, '.', ':'))) AS putaway_created_ts,
    if(p.complete_date > toDate('1980-01-01') AND p.complete_date < toDate('2100-01-01'),
       parseDateTimeBestEffortOrNull(concat(toString(p.complete_date), ' ', replaceAll(p.complete_time, '.', ':'))),
       NULL) AS first_drop_ts,
    if(ch.open_tasks = 0, ch.last_done_ts, NULL) AS put_away_ts,
    if(h.h_arrived_date > toDate('1980-01-01'), h.h_arrived_ts, NULL) AS truck_arrived_ts,
    if(ch.open_tasks = 0 AND h.h_arrived_date > toDate('1980-01-01')
       AND ch.last_done_ts >= h.h_arrived_ts,
       dateDiff('minute', h.h_arrived_ts, ch.last_done_ts), NULL) AS dock_to_stock_minutes,
    ch.std_minutes AS std_minutes,
    toUInt8(1) AS pallet_count,
    ch.final_task_id AS final_task_id,
    ch.final_to_area AS final_to_area,
    ch.final_to_location AS final_to_location,
    if(p.complete_date > toDate('1980-01-01') AND p.complete_date < toDate('2100-01-01'),
       greatest(dateDiff('minute',
                parseDateTimeBestEffortOrNull(concat(toString(p.create_date), ' ', replaceAll(p.create_time, '.', ':'))),
                parseDateTimeBestEffortOrNull(concat(toString(p.complete_date), ' ', replaceAll(p.complete_time, '.', ':')))), 0),
       NULL) AS door_minutes,
    toUInt8(NOT (p.complete_date > toDate('1980-01-01') AND p.complete_date < toDate('2100-01-01'))) AS is_on_door,
    toUInt8(p.to_location_type = '51') AS is_penalty_box,
    trim(p.default_reason) AS default_reason_code
FROM ct_master.v_scwt_task AS p
INNER JOIN ch
    ON  ch.tenant_id = p.tenant_id
    AND ch.cpy_cd = p.cpy_cd
    AND ch.task_facl = p.task_facl
    AND ch.root_task_id = p.task_id
LEFT JOIN h
    ON  h.tenant_id = p.tenant_id
    AND h.cpy_cd = p.cpy_cd
    AND h.facl = p.task_facl
    AND h.whse = p.task_whse
    AND h.pr = p.pr
WHERE p.task_type = 'P'
  AND p.task_status != 'D';
