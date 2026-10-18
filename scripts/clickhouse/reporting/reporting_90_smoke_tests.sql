-- ============================================================================
-- Control Tower for Clicks -- smoke tests, v2
--
-- Supersedes 90_smoke_tests.sql (2026-08-20). Rewritten for the CDC feed model
-- and the rv_ / rh_ naming.
--
-- Run every statement top to bottom after a build. Two kinds appear:
--   COUNT  -- should return without error; non-zero where the source has rows
--   ASSERT -- should return ZERO ROWS. Any row is a defect, and the row names it.
--
-- No FORMAT clause anywhere: DbVisualizer over JDBC controls the output format
-- and rejects one.
-- ============================================================================


-- ---------------------------------------------------------------------------
-- 1. The layer answers at all
-- ---------------------------------------------------------------------------

-- COUNT: current-state views, one per feed pattern
SELECT count() AS tasks       FROM ct_reporting.rv_scwt_task;
SELECT count() AS customers   FROM ct_reporting.rv_scwt_customer;
SELECT count() AS movements   FROM ct_reporting.rv_scwt_item_movement;
SELECT count() AS items       FROM ct_reporting.rv_item_master;

-- COUNT: history views. Always >= the current count for the same table,
-- because every row is one change and a row can change many times.
SELECT count() AS task_changes FROM ct_reporting.rh_scwt_task;

-- COUNT: history carries the change type. Expect I, U and D once capture has
-- been running; a seeded-only database returns I alone.
SELECT _op AS change_type, count() AS changes
FROM ct_reporting.rh_scwt_task
GROUP BY _op ORDER BY changes DESC;


-- ---------------------------------------------------------------------------
-- 2. The build is complete
-- ---------------------------------------------------------------------------

-- COUNT: how many of each kind exist. Compare against the enabled feed count
-- printed by `python reporting_10_generate_views.py generate`.
SELECT multiIf(startsWith(name, 'rv_'), 'rv_ current',
               startsWith(name, 'rh_'), 'rh_ history',
               startsWith(name, 'dv_'), 'dv_ curated',
               'other') AS kind,
       count() AS n
FROM system.tables
WHERE database = 'ct_reporting' AND engine = 'View'
GROUP BY kind ORDER BY kind;

-- ASSERT: every rv_ view has its ct_master source view.
SELECT name AS orphan_view, concat('ct_master.v_', substring(name, 4)) AS missing_source
FROM system.tables
WHERE database = 'ct_reporting' AND startsWith(name, 'rv_')
  AND concat('v_', substring(name, 4)) NOT IN
      (SELECT name FROM system.tables WHERE database = 'ct_master')
ORDER BY name;

-- ASSERT: every rh_ view has its ct_master source view.
SELECT name AS orphan_view, concat('ct_master.vh_', substring(name, 4)) AS missing_source
FROM system.tables
WHERE database = 'ct_reporting' AND startsWith(name, 'rh_')
  AND concat('vh_', substring(name, 4)) NOT IN
      (SELECT name FROM system.tables WHERE database = 'ct_master')
ORDER BY name;

-- ASSERT: no ct_master current view has been left unexposed.
SELECT name AS unexposed_source
FROM system.tables
WHERE database = 'ct_master' AND startsWith(name, 'v_')
  AND concat('rv_', substring(name, 3)) NOT IN
      (SELECT name FROM system.tables WHERE database = 'ct_reporting')
ORDER BY name;

-- COUNT: the 9 dictionaries loaded, and how many keys each holds.
SELECT name, status, element_count, last_exception
FROM system.dictionaries
WHERE database = 'ct_reporting' ORDER BY name;

-- ASSERT: no dictionary failed to load.
SELECT name, last_exception
FROM system.dictionaries
WHERE database = 'ct_reporting' AND status != 'LOADED'
ORDER BY name;


-- ---------------------------------------------------------------------------
-- 3. The consumer contract holds
-- ---------------------------------------------------------------------------

-- ASSERT: every rv_, rh_ and dv_ view returns tenant_id (since 2026-10-11).
-- Measures carry it from their source; readers are limited to their own tenant
-- by row policy, not by hiding it. dv_calendar has no tenant and is exempt.
SELECT t.name AS view_name
FROM system.tables AS t
WHERE t.database = 'ct_reporting'
  AND (startsWith(t.name, 'rv_') OR startsWith(t.name, 'rh_') OR startsWith(t.name, 'dv_'))
  AND t.name != 'dv_calendar'
  AND t.name NOT IN (SELECT table FROM system.columns
                     WHERE database = 'ct_reporting' AND name = 'tenant_id')
ORDER BY view_name;

-- ASSERT: every dv_ view that returns tenant_id also returns company_code.
SELECT c.table AS view_name
FROM system.columns AS c
WHERE c.database = 'ct_reporting' AND startsWith(c.table, 'dv_') AND c.name = 'tenant_id'
  AND c.table NOT IN (SELECT table FROM system.columns
                      WHERE database = 'ct_reporting' AND name = 'company_code')
ORDER BY view_name;

-- ASSERT: no bookkeeping column is exposed on a current-state view.
SELECT table AS view_name, name AS leaked_column
FROM system.columns
WHERE database = 'ct_reporting'
  AND startsWith(table, 'rv_')
  AND name IN ('_op', '_commitseq', '_intentseq', '_commit_ts',
               '_captured_at', '_ingested_at', 'is_deleted')
ORDER BY table, name;

-- ASSERT: rh_ views expose the three change columns and nothing more.
SELECT table AS view_name, name AS leaked_column
FROM system.columns
WHERE database = 'ct_reporting'
  AND startsWith(table, 'rh_')
  AND name IN ('_intentseq', '_captured_at', '_ingested_at', 'is_deleted')
ORDER BY table, name;

-- ASSERT: tenant_id is UInt16 everywhere in ct_master. The dictionaries in
-- reporting_20_dictionaries.sql declare UInt16 keys; anything else here and the
-- dictGet() calls in the curated views are passing the wrong type.
SELECT DISTINCT type AS tenant_id_type
FROM system.columns
WHERE database = 'ct_master' AND name = 'tenant_id' AND type != 'UInt16';

-- ASSERT: the exposed view returns exactly what its source returns -- no rows
-- lost or added by the second layer. One table, cheap to run; widen if a
-- mismatch is ever seen.
SELECT view_name, exposed_rows, source_rows
FROM
(
    SELECT 'rv_scwt_task'                                AS view_name,
           (SELECT count() FROM ct_reporting.rv_scwt_task) AS exposed_rows,
           (SELECT count() FROM ct_master.v_scwt_task)     AS source_rows
)
WHERE exposed_rows != source_rows;


-- ---------------------------------------------------------------------------
-- 4. Dictionaries resolve through the new source
-- ---------------------------------------------------------------------------

-- COUNT: task type labels come back. A blank task_desc on every row means the
-- dictionary loaded empty or the key tuple does not match.
SELECT dictGet('ct_reporting.task_type_dict', 'task_desc',
               tuple(t.tenant_id, t.cpy_cd, t.task_facl, t.task_whse, t.task_type)) AS task_desc,
       count() AS tasks
FROM ct_master.v_scwt_task AS t
GROUP BY task_desc ORDER BY tasks DESC LIMIT 10;

-- COUNT: how much of the task volume gets no label at all.
SELECT countIf(task_type_description = '') AS unlabelled,
       count()                             AS total
FROM ct_reporting.dv_task;


-- ---------------------------------------------------------------------------
-- 5. Calendar
-- ---------------------------------------------------------------------------

SELECT count() AS days, min(calendar_date) AS first_day, max(calendar_date) AS last_day
FROM ct_reporting.dv_calendar;


-- ---------------------------------------------------------------------------
-- 6. Curated views
-- ---------------------------------------------------------------------------

SELECT count() AS tasks, sum(is_complete) AS completed FROM ct_reporting.dv_task;
SELECT count() AS ship_lines, sum(shipped_qty) AS shipped FROM ct_reporting.dv_shipment_line;
SELECT count() AS receipt_lines FROM ct_reporting.dv_receipt_line;
SELECT count() AS adjustments FROM ct_reporting.dv_adjustment;
SELECT count() AS movements FROM ct_reporting.dv_movement;
SELECT count() AS sessions FROM ct_reporting.dv_labour_session;
SELECT count() AS bookings FROM ct_reporting.dv_booking;
SELECT count() AS items FROM ct_reporting.dv_item;
SELECT count() AS locations FROM ct_reporting.dv_location;
-- FRD measure views (2026-10-05)
SELECT count() AS assignments, sum(case_qty) AS shippers, sum(actual_minutes) AS minutes FROM ct_reporting.dv_assignment;
SELECT count() AS assignment_lines, sum(picked_units) AS units FROM ct_reporting.dv_assignment_line;
SELECT count() AS plan_lines, sum(released_units) AS released_units, sum(released_shippers) AS released_shippers, sum(scratched_shippers) AS scratched FROM ct_reporting.dv_planned_shipment_line;
SELECT count() AS counts, sum(is_accurate) AS accurate, sum(is_pick_face) AS pick_face FROM ct_reporting.dv_cycle_count;
SELECT count() AS receipt_lines_with_pack, round(sum(planned_pallets)) AS planned_pallets, round(sum(received_pallets_calc)) AS received_pallets, round(sum(received_shippers)) AS received_shippers FROM ct_reporting.dv_receipt_line WHERE pack_units > 0;
SELECT count() AS bookings, sum(is_arrived) AS arrived, sum(is_on_time) AS on_time FROM ct_reporting.dv_booking;
SELECT warehouse_code, sum(is_pick_face) AS pick_slots, sum(is_pick_face * has_item_assigned) AS pick_assigned, sum(is_reserve) AS reserve_slots, sum(is_reserve * has_pallet) AS reserve_with_pallet, any(snapshot_date) AS snapshot_date FROM ct_reporting.dv_location GROUP BY warehouse_code;
SELECT count() AS budget_days, sum(is_period_first_day) AS budgets, sum(budget_value) AS budgeted FROM ct_reporting.dv_budget;
SELECT count() AS employees FROM ct_reporting.dv_employee;
SELECT count() AS customers FROM ct_reporting.dv_customer;
SELECT count() AS vendors FROM ct_reporting.dv_vendor;
SELECT count() AS traders FROM ct_reporting.dv_trader;

-- dv_inventory_position reads the batch-loaded snapshot table, not a CDC feed.
-- It returns rows only after the daily snapshot job has run, and it must always
-- be grouped by snapshot_date -- summing across dates counts each pallet once
-- per day.
SELECT snapshot_date, count() AS pallet_lines, sum(on_hand_qty) AS on_hand
FROM ct_reporting.dv_inventory_position
GROUP BY snapshot_date ORDER BY snapshot_date DESC LIMIT 5;


-- ---------------------------------------------------------------------------
-- 7. Measure views (kv_) and their support views (kv__)
--
-- Built by the Config API, not by this folder; run step 60 first. The kv__
-- support views are excluded from the per-measure checks.
-- ---------------------------------------------------------------------------

-- COUNT: measure views
SELECT count() AS measure_views
FROM system.tables
WHERE database = 'ct_reporting' AND startsWith(name, 'kv_') AND NOT startsWith(name, 'kv__');

-- ASSERT: every measure view has bucket DateTime and bucket_date Date.
SELECT t.name AS view_name, 'missing or mistyped bucket / bucket_date' AS problem
FROM system.tables AS t
WHERE t.database = 'ct_reporting' AND startsWith(t.name, 'kv_') AND NOT startsWith(t.name, 'kv__')
  AND (SELECT count() FROM system.columns AS c
       WHERE c.database = 'ct_reporting' AND c.table = t.name
         AND ((c.name = 'bucket' AND c.type = 'DateTime') OR (c.name = 'bucket_date' AND c.type = 'Date'))) != 2
ORDER BY view_name;

-- ASSERT: no measure view has a column Power BI cannot load as is.
SELECT table AS view_name, name AS column_name, type
FROM system.columns
WHERE database = 'ct_reporting' AND startsWith(table, 'kv_')
  AND (type LIKE '%UInt64%' OR type LIKE '%Decimal%' OR type LIKE '%Int128%' OR type LIKE '%Int256%')
ORDER BY view_name, column_name;

-- ASSERT: the three support views exist.
SELECT v AS missing_view
FROM (SELECT arrayJoin(['kv__catalog', 'kv__status', 'kv__thresholds']) AS v)
WHERE v NOT IN (SELECT name FROM system.tables WHERE database = 'ct_reporting')
ORDER BY v;

-- ASSERT: dv_warehouse has one row per warehouse_key.
SELECT warehouse_key, count() AS rows
FROM ct_reporting.dv_warehouse
GROUP BY warehouse_key HAVING rows > 1
ORDER BY warehouse_key;

-- ASSERT: no consumer role reaches ct_metric.
SELECT role_name, database
FROM system.grants
WHERE database = 'ct_metric' AND role_name IN ('ct_powerbi_reader', 'ct_app_reader');

-- ASSERT: every shipper quantity on a planned shipment line is a finite number.
-- A divide by a zero pack quantity gives NaN or Inf, and one such row turns
-- every sum over the view into NaN (fixed 16 Oct 2026).
SELECT company_code, warehouse_code, item_code, ship_pack_qty,
       order_shippers, released_shippers, shipped_shippers, scratched_shippers
FROM ct_reporting.dv_planned_shipment_line
WHERE NOT (isFinite(order_shippers) AND isFinite(released_shippers)
           AND isFinite(shipped_shippers) AND isFinite(scratched_shippers))
LIMIT 20;

-- ASSERT: dv_budget spreads exactly -- the days of every budget sum to the keyed
-- value (budgets plan B1). A row means a slice or remainder went wrong.
SELECT tenant_id, company_code, facility_code, warehouse_code, section_code,
       activity_code, period_type, period_start,
       sum(budget_value) AS spread, any(period_budget_value) AS keyed
FROM ct_reporting.dv_budget
GROUP BY tenant_id, company_code, facility_code, warehouse_code, section_code,
         activity_code, period_type, period_start
HAVING spread != keyed
LIMIT 20;

-- ASSERT: dv_budget has one row per budget per day of its period.
SELECT tenant_id, company_code, warehouse_code, section_code, activity_code,
       period_type, period_start, count() AS days
FROM ct_reporting.dv_budget
GROUP BY tenant_id, company_code, facility_code, warehouse_code, section_code,
         activity_code, period_type, period_start
HAVING days != multiIf(period_type = 'month', toDayOfMonth(toLastDayOfMonth(period_start)),
                       period_type = 'week', 7, 1)
LIMIT 20;


-- ---------------------------------------------------------------------------
-- 8. Not tested here
-- ---------------------------------------------------------------------------
-- vs_pallet_detail -- the snapshot series view. Still to be written; it was in
-- the 2026-08-20 test file but no such view exists under the CDC build.
-- Grants  -- 50_roles_grants.sql creates roles but no user. Test the grant by
-- creating a real account and confirming it can read ct_reporting and cannot
-- read ct_master.

-- COUNT: the AI question card status views (plan 2.2) and the parameters they read.
SELECT count() AS parameters FROM ct_reporting.dv_parameter;
SELECT count() AS receipts_due, sum(is_arrived) AS arrived, sum(is_late_arrival) AS late FROM ct_reporting.dv_receipt_due;
SELECT count() AS shipments_due, sum(is_closed) AS closed FROM ct_reporting.dv_shipment_due;
SELECT count() AS open_putaways FROM ct_reporting.dv_putaway_backlog;
SELECT count() AS open_assignments FROM ct_reporting.dv_open_assignment;
