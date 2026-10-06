-- ============================================================================
-- Control Tower for Clicks -- curated data views, v2
--
-- Supersedes 40_curated_views.sql (2026-08-20). Same view definitions, one
-- change: every source is now ct_master.v_<table> instead of ct_master.<table>.
--
-- WHY. Under the CDC feed model each captured table is stored as two tables,
-- <table>_raw and <table>_current, and ct_replica_writer creates a view
-- ct_master.v_<table> over the current table that applies FINAL and hides the
-- deleted rows. The old names (ct_master.scwt_task and so on) no longer exist,
-- so every view in the 2026-08-20 file fails.
--
-- FINAL has been removed here because ct_master.v_<table> already applies it.
-- Writing FINAL twice is not an error, but it hides where the work happens and
-- it is what caused the September engine mismatch: a view asking for FINAL on a
-- table whose engine could not do it. Only one layer decides now, and it is not
-- this file.
--
-- tenant_id is still available: ct_master.v_<table> returns it, which is what
-- the dictGet() key tuples below need. The exposed rv_/rh_ views are the layer
-- that drops it.
--
-- EXCEPTION: dv_inventory_position still reads ct_master.snapshot_pallet_detail
-- with FINAL. That table is loaded by the daily batch job, not by CDC, so it has
-- no v_ view. Revisit when the snapshot_pallet_detail / _new duplication is
-- settled.
--
-- Rules applied (View Layer Spec 7.2), unchanged:
--   * one grain per view, stated in its header comment
--   * labels come from the dictionaries in reporting_20_dictionaries.sql, never joins
--   * every numeric column is additive over every dimension the view carries
--   * flags are UInt8 0/1 so they sum to counts
--   * durations carry their unit in the column name
--
-- Not yet buildable (source tables still absent):
--   dv_assignment   needs scwt_assign_header / scwt_assign_detail
--   dv_count        needs scwt_pi_log
--   dv_pick_event   needs ct_event
--
-- Rewritten 2026-09-16.
-- ============================================================================


-- ============================================================================
-- CONFORMED DIMENSIONS
-- ============================================================================

-- dv_item — one row per item per facility/warehouse (the CSnx item grain).
-- The item master lands in ct_master.item_master (there is no scwt_item).
CREATE OR REPLACE VIEW ct_reporting.dv_item
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    cpy_cd                       AS company_code,
    item_facl                    AS facility_code,
    item_whse                    AS warehouse_code,
    item_owner                   AS item_owner,
    item_code                    AS item_code,
    item_desc                    AS item_description,
    item_size                    AS item_size,
    item_stat                    AS item_status_code,
    commodity                    AS commodity_code,
    sub_comm                     AS sub_commodity_code,
    fam_group                    AS family_group_code,
    shelf_life                   AS shelf_life_days,
    item_rotn_type               AS rotation_type_code,
    inventory_value              AS inventory_value
FROM ct_master.v_item_master;

-- dv_location — one row per location per warehouse.
-- The location master lands in ct_master.location (there is no scwt_location).
CREATE OR REPLACE VIEW ct_reporting.dv_location
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    cpy_cd                       AS company_code,
    loc_facl                     AS facility_code,
    loc_whse                     AS warehouse_code,
    location                     AS location_code,
    location_type                AS location_type_code,
    aisle                        AS aisle,
    bay                          AS bay,
    whse_sect                    AS section_code,
    slot_type                    AS slot_type_code,
    slot_stat                    AS slot_status_code,
    slot_size                    AS slot_size_code,
    access_area                  AS access_area_code,
    -- flags sum to counts: sum(is_pick_face) = pick faces in the selection
    toUInt8(pick_positions > 0)  AS is_pick_face,
    toUInt8(res_positions  > 0)  AS is_reserve,
    pick_positions               AS pick_positions,
    res_positions                AS reserve_positions
FROM ct_master.v_location;

-- dv_employee — one row per employee (scwt_employee grain; the slim
-- ct_master.employee table is one row per employee per site).
CREATE OR REPLACE VIEW ct_reporting.dv_employee
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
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

-- dv_customer — one row per customer (store) per site.
-- NOTE: SCWT_CUSTOMER carries no store name; delivery-point names live on the
-- trader table. The Clicks/Medical channel column is still unconfirmed
-- (spec §16) — add it here the moment its source is agreed.
CREATE OR REPLACE VIEW ct_reporting.dv_customer
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    cpy_cd                       AS company_code,
    facl                         AS facility_code,
    whse                         AS warehouse_code,
    customer_code                AS customer_code,
    customer_status              AS customer_status_code,
    customer_type                AS customer_type_code,
    cust_profile                 AS customer_profile_code,
    container_type               AS container_type_code
FROM ct_master.v_scwt_customer;

-- dv_vendor — one row per vendor per site.
-- NOTE: SCWT_VENDOR carries no vendor name; vendor_manfacturer is the closest
-- label and buyer_code the working attribute. Confirm the naming source.
CREATE OR REPLACE VIEW ct_reporting.dv_vendor
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    cpy_cd                       AS company_code,
    facl                         AS facility_code,
    whse                         AS warehouse_code,
    vendor_code                  AS vendor_code,
    vendor_manfacturer           AS manufacturer,
    buyer_code                   AS buyer_code
FROM ct_master.v_vendor;

-- dv_trader — one row per trader per site: the named delivery points.
CREATE OR REPLACE VIEW ct_reporting.dv_trader
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    cpy_cd                       AS company_code,
    facl                         AS facility_code,
    whse                         AS warehouse_code,
    trader_code                  AS trader_code,
    trader_type                  AS trader_type_code,
    trader_name                  AS trader_name,
    city                         AS city,
    state_region                 AS state_region,
    brand                        AS brand
FROM ct_master.v_trader;

-- dv_warehouse — one row per company / facility / warehouse (the
-- scwt_whse_parms grain). warehouse_key is the one-column key Power BI
-- relationships need: every kv_ measure view that carries all three codes has
-- the same concat, so two measures from different sources slice by the same
-- warehouse. Added 2026-10-03 for the metric definitions (plan Task 14).
CREATE OR REPLACE VIEW ct_reporting.dv_warehouse
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    p.cpy_cd                     AS company_code,
    p.facl                       AS facility_code,
    p.whse                       AS warehouse_code,
    concat(toString(p.cpy_cd), '|', toString(p.facl), '|',
           toString(p.whse))     AS warehouse_key
FROM ct_master.v_scwt_whse_parms AS p;


-- ============================================================================
-- FACT VIEWS
-- ============================================================================

-- dv_task — one row per task. The view behind the task and picking cards.
-- Timestamps assembled from CSnx date+time pairs; NULL when the source pair
-- is empty. is_complete uses the completion date (a task never completed
-- carries an empty date, which imports as the Date epoch) — confirm against
-- task_status codes in scct_validvaldsc when those are documented.
CREATE OR REPLACE VIEW ct_reporting.dv_task
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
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
    toUInt8(t.complete_date > toDate('1970-01-01'))  AS is_complete,
    toUInt8(t.complete_date = toDate('1970-01-01'))  AS is_open,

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

-- dv_adjustment — one row per adjustment line. Behind the inventory
-- adjustment cards and adjustments-per-thousand-picks.
CREATE OR REPLACE VIEW ct_reporting.dv_adjustment
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    t.cpy_cd                     AS company_code,
    t.facl                       AS facility_code,
    t.whse                       AS warehouse_code,
    t.adjustment_no              AS adjustment_no,
    t.adjustment_recno           AS adjustment_line,
    t.adj_reason_code            AS reason_code,
    dictGet('ct_reporting.adj_reason_dict', 'adj_reason_desc',
            tuple(t.tenant_id, t.cpy_cd, t.adj_reason_code)) AS reason_description,
    t.item_owner                 AS item_owner,
    t.item_code                  AS item_code,
    dictGet('ct_reporting.item_dict', 'item_desc',
            tuple(t.tenant_id, t.cpy_cd, t.item_owner,
                  t.item_code))  AS item_description,
    t.location                   AS location_code,
    -- signed, additive quantities — a net-adjustments card is one sum
    t.adj_qty_packs              AS adjusted_qty_packs,
    t.adj_qty_units              AS adjusted_qty_units,
    t.inventory_value            AS inventory_value,
    1                            AS adjustment_count,
    t.reference_date             AS reference_date,
    parseDateTimeBestEffortOrNull(concat(toString(t.maint_date), ' ',
        replaceAll(t.maint_time, '.', ':')))         AS as_at
FROM ct_master.v_scwt_adjustment AS t;

-- dv_movement — one row per stock movement (the core inventory transaction
-- log). Behind putaway/replenishment volume cards.
CREATE OR REPLACE VIEW ct_reporting.dv_movement
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    t.cpy_cd                     AS company_code,
    t.item_facl                  AS facility_code,
    t.item_whse                  AS warehouse_code,
    t.imi_seq                    AS movement_seq,
    t.movement_type              AS movement_type_code,
    t.reason_code                AS reason_code,
    t.item_owner                 AS item_owner,
    t.item_code                  AS item_code,
    dictGet('ct_reporting.item_dict', 'item_desc',
            tuple(t.tenant_id, t.cpy_cd, t.item_owner,
                  t.item_code))  AS item_description,
    t.from_location              AS from_location,
    t.to_location                AS to_location,
    t.employee                   AS employee_code,
    dictGet('ct_reporting.employee_dict', 'employee_name',
            tuple(t.tenant_id, t.cpy_cd, t.employee))  AS employee_name,
    t.task_id                    AS task_id,
    t.imi_qty                    AS moved_qty,
    1                            AS movement_count,
    t.maint_date                 AS movement_date,
    parseDateTimeBestEffortOrNull(concat(toString(t.maint_date), ' ',
        replaceAll(t.maint_time, '.', ':')))         AS as_at
FROM ct_master.v_scwt_item_movement AS t;

-- dv_shipment_line — one row per shipment line; header attributes repeated
-- onto the line under a header_ prefix and NEVER summed at this grain
-- (sum(header_total_cases) multiplies by the line count — spec §7.5).
-- Feeds the fill-rate components: order_qty and shipped_qty are additive.
CREATE OR REPLACE VIEW ct_reporting.dv_shipment_line
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    l.cpy_cd                     AS company_code,
    l.ship_facl                  AS facility_code,
    l.ship_whse                  AS warehouse_code,
    l.plan_shipment              AS shipment_no,
    l.plan_ship_line             AS shipment_line,
    l.customer_code              AS customer_code,
    l.order_number               AS order_number,
    l.order_line                 AS order_line,
    l.line_status                AS line_status_code,
    l.order_type                 AS order_type_code,
    l.item_owner                 AS item_owner,
    l.item_code                  AS item_code,
    dictGet('ct_reporting.item_dict', 'item_desc',
            tuple(l.tenant_id, l.cpy_cd, l.item_owner,
                  l.item_code))  AS item_description,

    -- additive at line grain — the fill-rate numerator and denominator
    l.order_qty                  AS order_qty,
    l.accepted_qty               AS accepted_qty,
    l.shipped_qty                AS shipped_qty,
    l.remaining_qty              AS remaining_qty,
    l.picked_weight              AS picked_weight,
    1                            AS line_count,
    toUInt8(l.shipped_qty >= l.order_qty AND l.order_qty > 0) AS is_line_filled,

    -- header attributes: filter and group by these, never sum them
    h.shipment_status            AS header_shipment_status_code,
    h.ship_to_trader             AS header_ship_to_trader,
    h.route                      AS header_route,
    h.ship_date                  AS header_ship_date,
    h.total_lines                AS header_total_lines,
    h.total_cases                AS header_total_cases,
    h.total_weight               AS header_total_weight,

    parseDateTimeBestEffortOrNull(concat(toString(l.maint_date), ' ',
        replaceAll(l.maint_time, '.', ':')))         AS as_at
FROM ct_master.v_scwt_ship_lin AS l
INNER JOIN ct_master.v_scwt_ship_hdr AS h
    ON  h.tenant_id     = l.tenant_id
    AND h.cpy_cd        = l.cpy_cd
    AND h.ship_facl     = l.ship_facl
    AND h.ship_whse     = l.ship_whse
    AND h.plan_shipment = l.plan_shipment;

-- dv_receipt_line — one row per purchase receipt line. Feeds received
-- volumes (M-031/M-036 detail) and dock-to-stock when timestamps land.
CREATE OR REPLACE VIEW ct_reporting.dv_receipt_line
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    l.cpy_cd                     AS company_code,
    l.facl                       AS facility_code,
    l.whse                       AS warehouse_code,
    l.pr                         AS receipt_no,
    l.pr_line                    AS receipt_line,
    l.pr_line_stat               AS line_status_code,
    l.item_owner                 AS item_owner,
    l.item_code                  AS item_code,
    dictGet('ct_reporting.item_dict', 'item_desc',
            tuple(l.tenant_id, l.cpy_cd, l.item_owner,
                  l.item_code))  AS item_description,

    -- additive at line grain
    l.expected_qty               AS expected_qty,
    l.received_qty               AS received_qty,
    l.damaged_qty                AS damaged_qty,
    l.received_qty - l.expected_qty AS variance_qty,
    1                            AS line_count,
    toUInt8(l.received_qty >= l.expected_qty AND l.expected_qty > 0) AS is_line_complete,

    -- header attributes: never sum at line grain
    h.pr_type                    AS header_receipt_type_code,
    h.from_trader                AS header_from_trader,
    h.booking_id                 AS header_booking_id,
    h.schd_date                  AS header_scheduled_date,
    h.receive_date               AS header_received_date,
    h.total_in_pallets           AS header_total_pallets,
    h.total_cases                AS header_total_cases,

    parseDateTimeBestEffortOrNull(concat(toString(l.maint_date), ' ',
        replaceAll(l.maint_time, '.', ':')))         AS as_at
FROM ct_master.v_scwt_pr_line AS l
INNER JOIN ct_master.v_scwt_pr_header AS h
    ON  h.tenant_id = l.tenant_id
    AND h.cpy_cd    = l.cpy_cd
    AND h.facl      = l.facl
    AND h.whse      = l.whse
    AND h.pr        = l.pr;

-- dv_booking — one row per inbound booking. Feeds planned-receiving and
-- arrived-on-time detail (M-032, M-069).
CREATE OR REPLACE VIEW ct_reporting.dv_booking
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    t.cpy_cd                     AS company_code,
    t.facl                       AS facility_code,
    t.whse                       AS warehouse_code,
    t.booking_id                 AS booking_id,
    t.trader_code                AS trader_code,
    t.trader_type                AS trader_type_code,
    t.trader_name                AS trader_name,
    t.schedule_date              AS scheduled_date,
    parseDateTimeBestEffortOrNull(concat(toString(t.schedule_date), ' ',
        replaceAll(ifNull(t.schedule_time, ''), '.', ':'))) AS scheduled_ts,
    parseDateTimeBestEffortOrNull(concat(toString(t.truck_arrive_date), ' ',
        replaceAll(ifNull(t.truck_arrive_time, ''), '.', ':'))) AS truck_arrived_ts,
    -- additive planned volumes
    t.total_prs                  AS planned_receipts,
    t.total_pallets              AS planned_pallets,
    1                            AS booking_count,
    toUInt8(t.truck_arrive_date IS NOT NULL
        AND t.truck_arrive_date > toDate('1970-01-01')) AS is_arrived,
    parseDateTimeBestEffortOrNull(concat(toString(t.maint_date), ' ',
        replaceAll(t.maint_time, '.', ':')))         AS as_at
FROM ct_master.v_scwt_booking AS t;

-- dv_labour_session — one row per employee activity session (sign-on to
-- sign-off). The person-hours denominator behind every rate measure.
-- percent_eff is deliberately NOT exposed: it is a stored ratio, and rule C5
-- says ratios are re-derived from components at the chosen window —
-- sum(standard_minutes) / sum(actual_minutes) at the card.
CREATE OR REPLACE VIEW ct_reporting.dv_labour_session
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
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

-- dv_inventory_position — one row per pallet-detail line per snapshot date.
-- snapshot_date is a mandatory grouping dimension: summing across dates
-- counts the same pallet once per day (spec §6.4). Stock-on-hand trending
-- and M-018 live here.
CREATE OR REPLACE VIEW ct_reporting.dv_inventory_position
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    t.snapshot_date              AS snapshot_date,
    t.cpy_cd                     AS company_code,
    t.facl                       AS facility_code,
    t.whse                       AS warehouse_code,
    t.item_owner                 AS item_owner,
    t.item_code                  AS item_code,
    dictGet('ct_reporting.item_dict', 'item_desc',
            tuple(t.tenant_id, t.cpy_cd, t.item_owner,
                  t.item_code))  AS item_description,
    t.current_location           AS location_code,
    t.inventory_stat             AS inventory_status_code,
    t.inventory_type             AS inventory_type_code,
    t.lot_code                   AS lot_code,
    -- additive within one snapshot_date
    t.pallet_qty                 AS on_hand_qty,
    t.pallet_avail_qty           AS available_qty,
    t.pallet_weight              AS pallet_weight,
    1                            AS pallet_line_count,
    t.date_received              AS date_received
FROM ct_master.snapshot_pallet_detail AS t FINAL;
