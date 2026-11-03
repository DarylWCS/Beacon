-- DESIGN OF RECORD (2026-10-19): the objects in this file are also in clickhouse/schema/,
-- one file per object, which the schema manager (ct-config -> Schema) checks every server
-- against. Change both until the numbered steps become wrappers (schema manager plan, Phase 4).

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
-- tenant_id: ct_master.v_<table> returns it, which is what the dictGet() key
-- tuples below need. Since 2026-10-11 every dv_ view also returns it, as the
-- column before company_code, and so do the rv_/rh_ views: measures carry
-- tenant and company from their source, and readers are limited to their own
-- tenant by row policy, not by hiding the column
-- (docs/superpowers/specs/2026-10-11-tenant-and-company-in-measure-views-design.md).
-- A view that joins takes tenant_id from the same table as company_code; every
-- join already matches on tenant_id.
--
-- EXCEPTION: dv_inventory_position (and dv_location's pallet flag) still read
-- ct_master.snapshot_pallet_detail with FINAL. That table is loaded by the
-- daily batch job, not by CDC, so it has no v_ view. Revisit when the
-- snapshot_pallet_detail / _new duplication is settled.
-- EXCEPTION: dv_budget reads ct_plan.budget_values with FINAL. That table is
-- written by ct-api from ct_config.budgets, not by CDC, so it has no v_ view.
--
-- Rules applied (View Layer Spec 7.2), unchanged:
--   * one grain per view, stated in its header comment
--   * labels come from the dictionaries in reporting_20_dictionaries.sql, never joins
--   * every numeric column is additive over every dimension the view carries
--   * flags are UInt8 0/1 so they sum to counts
--   * durations carry their unit in the column name
--
-- 2026-10-05: added the FRD measure views dv_assignment, dv_assignment_line,
-- dv_planned_shipment_line, dv_cycle_count, and pack conversion columns on
-- dv_receipt_line. Source: CT_FRD_Measures_Review_v0.2.xlsx (Daryl, 4 Oct).
-- Each is a source for kv_ measures (Config UI -> Measures -> Replica views).
--
-- Pack conversion rule used below: item_pack.pack_qty is units per pack for
-- the pack code on the row, so <qty> * pack_qty = units. Ship-pack conversion
-- (units / pack_qty of the SHIP pack) is not done yet: which pack code is the
-- ship pack is still to be confirmed. Assignment quantities are already in
-- ship packs (Daryl, 4 Oct).
--
-- 2026-10-16: added dv_budget, budgets keyed in ct-config spread to days
-- (docs/superpowers/specs/2026-10-16-budgets-in-clickhouse-design.md).
-- ct_plan.budget_values must exist before this file runs: ct-api creates it
-- on startup, or take its DDL from GET /api/v1/budgets/ddl.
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
    tenant_id                    AS tenant_id,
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
-- 2026-10-16: has_item_assigned (an item_pickslot row names this slot) and
-- has_pallet (a pallet sat here in the latest inventory snapshot) feed
-- M-016/M-017. as_at is the day the view is read, so a snapshot measure on
-- it gets one value per day; snapshot_date says how old the pallet data is.
CREATE OR REPLACE VIEW ct_reporting.dv_location
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
WITH latest_snapshot AS (
    -- the latest end-of-day pallet position (pallet spec D8)
    SELECT max(snapshot_date) AS d FROM ct_master.pallet_detail_eod
),
slots_with_item AS (
    SELECT DISTINCT tenant_id, cpy_cd, loc_facl, loc_whse, pick_slot
    FROM ct_master.v_scwt_item_pickslot
),
slots_with_pallet AS (
    -- current_location arrives trimmed (the feed trims, D11)
    SELECT DISTINCT tenant_id, cpy_cd, facl, whse, current_location
    FROM ct_master.pallet_detail_eod FINAL
    WHERE snapshot_date = (SELECT d FROM latest_snapshot)
)
SELECT
    l.tenant_id                  AS tenant_id,
    l.cpy_cd                     AS company_code,
    l.loc_facl                   AS facility_code,
    l.loc_whse                   AS warehouse_code,
    l.location                   AS location_code,
    l.location_type              AS location_type_code,
    l.aisle                      AS aisle,
    l.bay                        AS bay,
    l.whse_sect                  AS section_code,
    l.slot_type                  AS slot_type_code,
    l.slot_stat                  AS slot_status_code,
    l.slot_size                  AS slot_size_code,
    l.access_area                AS access_area_code,
    -- flags sum to counts: sum(is_pick_face) = pick faces in the selection
    toUInt8(l.pick_positions > 0) AS is_pick_face,
    toUInt8(l.res_positions  > 0) AS is_reserve,
    l.pick_positions             AS pick_positions,
    l.res_positions              AS reserve_positions,
    -- a LEFT JOIN miss gives '' in ClickHouse (join_use_nulls = 0), not NULL
    toUInt8(i.pick_slot != '')              AS has_item_assigned,
    toUInt8(p.current_location != '')       AS has_pallet,
    1                            AS location_count,
    toDate(now())                AS as_at,
    (SELECT d FROM latest_snapshot) AS snapshot_date
FROM ct_master.v_location AS l
LEFT JOIN slots_with_item AS i
    ON  i.tenant_id = l.tenant_id AND i.cpy_cd = l.cpy_cd
    AND i.loc_facl  = l.loc_facl  AND i.loc_whse = l.loc_whse
    AND i.pick_slot = l.location
LEFT JOIN slots_with_pallet AS p
    ON  p.tenant_id = l.tenant_id AND p.cpy_cd = l.cpy_cd
    AND p.facl      = l.loc_facl  AND p.whse   = l.loc_whse
    -- warehouse 02's location codes are stored padded (D15)
    AND p.current_location = trimRight(l.location);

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

-- dv_customer — one row per customer (store) per site.
-- NOTE: SCWT_CUSTOMER carries no store name; delivery-point names live on the
-- trader table. The Clicks/Medical channel column is still unconfirmed
-- (spec §16) — add it here the moment its source is agreed.
CREATE OR REPLACE VIEW ct_reporting.dv_customer
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    tenant_id                    AS tenant_id,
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
    tenant_id                    AS tenant_id,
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
    tenant_id                    AS tenant_id,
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
    p.tenant_id                  AS tenant_id,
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

-- dv_adjustment — one row per adjustment line. Behind the inventory
-- adjustment cards and adjustments-per-thousand-picks.
CREATE OR REPLACE VIEW ct_reporting.dv_adjustment
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    t.tenant_id                  AS tenant_id,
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
    t.tenant_id                  AS tenant_id,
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
-- Shipped shipments only (header status 4). Since 3 Nov 2026 the SCWT_SHIP_* feeds
-- write the plan tables, a ship row always winning over the plan row for the same key
-- (docs/superpowers/plans/2026-11-03-ship-into-plan-tables.md); the ship tables are gone.
CREATE OR REPLACE VIEW ct_reporting.dv_shipment_line
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    l.tenant_id                  AS tenant_id,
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
FROM ct_master.v_scwt_plan_ship_lin AS l
INNER JOIN ct_master.v_scwt_plan_ship_hdr AS h
    ON  h.tenant_id     = l.tenant_id
    AND h.cpy_cd        = l.cpy_cd
    AND h.ship_facl     = l.ship_facl
    AND h.ship_whse     = l.ship_whse
    AND h.plan_shipment = l.plan_shipment
WHERE h.shipment_status = '4';

-- dv_receipt_line — one row per purchase receipt line. Feeds received
-- volumes (M-031/M-036 detail) and dock-to-stock when timestamps land.
CREATE OR REPLACE VIEW ct_reporting.dv_receipt_line
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
WITH ship_pack AS (
    -- same rule as dv_planned_shipment_line: the shipper pack is
    -- item_master.boh_display_pack (EA or SP); blank / missing / 0 -> 1 unit
    SELECT
        m.tenant_id, m.cpy_cd, m.item_facl, m.item_whse, m.item_owner, m.item_code,
        if(ifNull(sp.pack_qty, 0) > 0, sp.pack_qty, 1)     AS ship_pack_qty
    FROM ct_master.v_item_master AS m
    LEFT JOIN ct_master.v_item_pack AS sp
        ON  sp.tenant_id      = m.tenant_id
        AND sp.cpy_cd         = m.cpy_cd
        AND sp.item_facl      = m.item_facl
        AND sp.item_whse      = m.item_whse
        AND sp.item_owner     = m.item_owner
        AND sp.item_code      = m.item_code
        AND sp.item_pack_code = m.boh_display_pack
)
SELECT
    l.tenant_id                  AS tenant_id,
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

    -- pack conversion (corrected 2026-10-16). Quantities on the PR line are
    -- UNITS: units / (pack_qty * ti * hi) reproduces the header pallet count
    -- (2,571 vs 2,713 for whse 01 on 15 Oct). item_pack_code names the
    -- storage pack: pack_qty = units per pack, ti * hi = packs per pallet.
    -- planned_pallets feeds M-032, received_pallets_calc M-031,
    -- received_shippers M-036 (shipper = item_master.boh_display_pack).
    l.item_pack_code             AS pack_code,
    p.pack_qty                   AS pack_units,
    l.expected_qty               AS expected_units,
    l.received_qty               AS received_units,
    if(p.pack_qty > 0, l.expected_qty / p.pack_qty, 0)      AS expected_packs,
    if(p.pack_qty > 0, l.received_qty / p.pack_qty, 0)      AS received_packs,
    if(p.pack_qty * p.ti * p.hi > 0,
       l.expected_qty / (p.pack_qty * p.ti * p.hi), 0)      AS planned_pallets,
    if(p.pack_qty * p.ti * p.hi > 0,
       l.received_qty / (p.pack_qty * p.ti * p.hi), 0)      AS received_pallets_calc,
    if(s.ship_pack_qty > 0, s.ship_pack_qty, 1)                              AS ship_pack_qty,
    l.expected_qty / if(s.ship_pack_qty > 0, s.ship_pack_qty, 1)             AS expected_shippers,
    l.received_qty / if(s.ship_pack_qty > 0, s.ship_pack_qty, 1)             AS received_shippers,

    -- header attributes: never sum at line grain
    h.pr_type                    AS header_receipt_type_code,
    h.from_trader                AS header_from_trader,
    h.booking_id                 AS header_booking_id,
    h.schd_date                  AS header_scheduled_date,
    parseDateTimeBestEffortOrNull(concat(toString(h.schd_date), ' ',
        replaceAll(ifNull(h.schd_time, ''), '.', ':')))         AS header_scheduled_ts,
    h.receive_date               AS header_received_date,
    parseDateTimeBestEffortOrNull(concat(toString(h.truck_arrived_date), ' ',
        replaceAll(ifNull(h.truck_arrived_time, ''), '.', ':'))) AS header_truck_arrived_ts,
    h.pr_stat                    AS header_status_code,
    h.delivery_method            AS header_delivery_method,
    h.receive_door               AS header_receive_door,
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
    AND h.pr        = l.pr
LEFT JOIN ct_master.v_item_pack AS p
    ON  p.tenant_id      = l.tenant_id
    AND p.cpy_cd         = l.cpy_cd
    AND p.item_facl      = l.item_facl
    AND p.item_whse      = l.item_whse
    AND p.item_owner     = l.item_owner
    AND p.item_code      = l.item_code
    AND p.item_pack_code = l.item_pack_code
LEFT JOIN ship_pack AS s
    ON  s.tenant_id  = l.tenant_id
    AND s.cpy_cd     = l.cpy_cd
    AND s.item_facl  = l.item_facl
    AND s.item_whse  = l.item_whse
    AND s.item_owner = l.item_owner
    AND s.item_code  = l.item_code;

-- dv_parameter -- operating parameters in force today, one row per tenant, facility,
-- carrier and key ('' = every facility / carrier). Keyed in ct-config Parameters;
-- ct_plan.parameter_values is ct-api's copy. Views read them through param_dict (step 20).
CREATE OR REPLACE VIEW ct_reporting.dv_parameter
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    tenant_id,
    facility_code,
    carrier_code,
    key,
    argMax(v, eff)                     AS value,
    argMax(n, eff)                     AS value_num,
    any(u)                             AS unit,
    max(eff)                           AS effective_from
FROM (
    SELECT tenant_id, facility_code, carrier_code, key, value AS v, value_num AS n,
           unit AS u, effective_from AS eff
    FROM ct_plan.parameter_values FINAL
    WHERE is_deleted = 0 AND effective_from <= today()
)
GROUP BY tenant_id, facility_code, carrier_code, key;

-- dv_booking — one row per inbound booking. Feeds planned-receiving and
-- arrived-on-time detail (M-032, M-069).
CREATE OR REPLACE VIEW ct_reporting.dv_booking
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    t.tenant_id                  AS tenant_id,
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
        AND t.truck_arrive_date > toDate('1980-01-01')) AS is_arrived,
    -- M-069: arrived within the arrival tolerance either side of the scheduled time.
    -- The tolerance is the parameter arrival_tolerance_min (seeded at 30, the literal
    -- this used to be); 30 still stands in if the parameter is deleted.
    toUInt8(t.truck_arrive_date > toDate('1980-01-01')
        AND abs(dateDiff('minute',
            parseDateTimeBestEffortOrNull(concat(toString(t.schedule_date), ' ',
                replaceAll(ifNull(t.schedule_time, ''), '.', ':'))),
            parseDateTimeBestEffortOrNull(concat(toString(t.truck_arrive_date), ' ',
                replaceAll(ifNull(t.truck_arrive_time, ''), '.', ':')))))
            <= coalesce(dictGetOrNull('ct_reporting.param_dict', 'value_num',
                            tuple(t.tenant_id, t.facl, '', 'arrival_tolerance_min')),
                        dictGetOrNull('ct_reporting.param_dict', 'value_num',
                            tuple(t.tenant_id, '', '', 'arrival_tolerance_min')), 30)) AS is_on_time,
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

-- dv_inventory_position — one row per pallet-detail line per end-of-day
-- position (ct_master.pallet_detail_eod: the state at Johannesburg midnight,
-- built from the audit stream's history; pallet spec D8). snapshot_date is a
-- mandatory grouping dimension: summing across dates counts the same pallet
-- once per day (spec §6.4). Stock-on-hand trending and M-018 live here. The
-- first columns are as before; the ones after date_received are new.
CREATE OR REPLACE VIEW ct_reporting.dv_inventory_position
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    t.snapshot_date              AS snapshot_date,
    t.tenant_id                  AS tenant_id,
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
    t.date_received              AS date_received,
    dictGet('ct_reporting.location_dict', 'whse_sect',
            tuple(t.tenant_id, t.cpy_cd, t.facl, t.whse,
                  t.current_location)) AS section_code,
    t.pr                         AS receipt_no,
    t.pr_line                    AS receipt_line,
    t.pallet_seq                 AS pallet_seq,
    t.pld_seq                    AS pallet_line,
    t.create_date                AS pallet_created_date
FROM ct_master.pallet_detail_eod AS t FINAL;

-- dv_pallet_position — one row per pallet (header) per end-of-day position
-- (ct_master.pallet_eod). snapshot_date is a mandatory grouping dimension,
-- as on dv_inventory_position.
CREATE OR REPLACE VIEW ct_reporting.dv_pallet_position
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    t.snapshot_date              AS snapshot_date,
    t.tenant_id                  AS tenant_id,
    t.cpy_cd                     AS company_code,
    t.facl                       AS facility_code,
    t.whse                       AS warehouse_code,
    t.pallet_seq                 AS pallet_seq,
    t.pallet_id                  AS pallet_id,
    t.item_owner                 AS item_owner,
    t.curr_location              AS location_code,
    t.whse_sect                  AS section_code,
    t.inventory_stat             AS inventory_status_code,
    t.inventory_type             AS inventory_type_code,
    t.container_type             AS container_type_code,
    t.customer_code              AS customer_code,
    t.ship_date                  AS ship_date,
    t.ship_route                 AS route,
    t.pallet_weight              AS pallet_weight,
    t.pallet_cube                AS pallet_cube,
    t.pallet_lines               AS pallet_lines,
    t.pallet_cases               AS pallet_cases,
    t.pallet_height              AS pallet_height,
    1                            AS pallet_count,
    toUInt8(t.being_received NOT IN ('', 'N')) AS is_being_received,
    toUInt8(t.hold_reason != '') AS is_on_hold
FROM ct_master.pallet_eod AS t FINAL;

-- dv_budget — one row per budget per calendar day (budgets spec D3).
-- Budgets are keyed in at day, week or month grain in ct-config
-- (ct_config.budgets) and copied by ct-api to ct_plan.budget_values. A month
-- row is spread over its days, a week row over seven, a day row stands as it
-- is. Every day takes value / days truncated to 4 places and the last day the
-- remainder, so the days of a period always sum to exactly what was keyed
-- (plan B1). Days are generated here, not joined to dv_calendar, so no budget
-- falls off the end of the calendar (B2). Calendar days, not working days
-- (D4): a weekday-only spread would change n_days and the slice only.
-- Measures on this view are daily. budget_value is additive over every
-- dimension; period_budget_value is the keyed value repeated on every day, for
-- display only, and must never be summed. sum(is_period_first_day) counts
-- budgets. The ClickHouse copy's version and id columns are left out: they are
-- sync machinery, not reporting columns.
CREATE OR REPLACE VIEW ct_reporting.dv_budget
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    b.tenant_id                  AS tenant_id,
    b.company_code               AS company_code,
    b.facility_code              AS facility_code,
    b.warehouse_code             AS warehouse_code,
    b.section_code               AS section_code,
    b.activity_code              AS activity_code,
    b.period_type                AS period_type,
    b.period_start               AS period_start,
    b.period_start + b.day_index AS budget_date,
    if(b.day_index = b.n_days - 1,
       b.keyed - b.slice * (b.n_days - 1),
       b.slice)                  AS budget_value,
    b.keyed                      AS period_budget_value,
    toUInt8(b.day_index = 0)     AS is_period_first_day
FROM
(
    SELECT
        tenant_id, company_code, facility_code, warehouse_code, section_code,
        activity_code, period_type, period_start,
        budget_value                                         AS keyed,
        toUInt16(multiIf(period_type = 'month', toDayOfMonth(toLastDayOfMonth(period_start)),
                         period_type = 'week',  7,
                         1))                                 AS n_days,
        toDecimal64(budget_value / n_days, 4)                AS slice,
        arrayJoin(range(n_days))                             AS day_index
    FROM ct_plan.budget_values FINAL
    WHERE is_deleted = 0
) AS b;


-- ============================================================================
-- FRD MEASURE VIEWS (added 2026-10-05)
-- ============================================================================

-- dv_assignment — one row per pick assignment (scwt_assign_header grain).
-- The picking family: M-001/044 shippers, M-074 lines, M-014 cube, and the
-- hours denominator for M-002/074/075 (actual_minutes is minutes, Daryl 4 Oct).
-- Quantities are already in ship packs. completed_ts is assign_date + end_time:
-- an assignment that crosses midnight is placed on its start date.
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
    parseDateTimeBestEffortOrNull(concat(toString(t.assign_date), ' ',
        replaceAll(ifNull(t.end_time, ''), '.', ':')))     AS completed_ts,
    parseDateTimeBestEffortOrNull(concat(toString(t.maint_date), ' ',
        replaceAll(t.maint_time, '.', ':')))               AS as_at
FROM ct_master.v_scwt_assign_header AS t;

-- dv_assignment_line — one row per assignment line (scwt_assign_detail grain).
-- M-050 units: picked_units = picked_qty * item_pack.pack_qty (Daryl 4 Oct).
-- The pack is the one in the item's own facility and warehouse (item_pack is keyed
-- per warehouse; joining without item_facl / item_whse repeated every line once per
-- warehouse and doubled picked_units -- fixed 19 Oct 2026). A line whose warehouse has
-- no such pack takes the item's pack from another warehouse, but only where every
-- warehouse has the same pack_qty; otherwise the join misses and pack_units is 0, as
-- before. Unmatched LEFT JOIN columns are type defaults here, hence the _hit flags.
-- picked_ts uses maint_date + maint_time, the last update of the line, until
-- a dedicated pick timestamp column is confirmed. section_code comes from the
-- pick slot's location record.
CREATE OR REPLACE VIEW ct_reporting.dv_assignment_line
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    d.tenant_id                  AS tenant_id,
    d.cpy_cd                     AS company_code,
    d.facl                       AS facility_code,
    d.whse                       AS warehouse_code,
    d.assignment                 AS assignment_id,
    d.wad_seq                    AS assignment_line,
    d.item_owner                 AS item_owner,
    d.item_code                  AS item_code,
    d.item_pack_code             AS pack_code,
    dictGet('ct_reporting.item_dict', 'item_desc',
            tuple(d.tenant_id, d.cpy_cd, d.item_owner, d.item_code)) AS item_description,
    d.from_slot                  AS pick_slot,
    dictGet('ct_reporting.location_dict', 'whse_sect',
            tuple(d.tenant_id, d.cpy_cd, d.loc_facl, d.loc_whse, d.from_slot)) AS section_code,
    d.from_aisle                 AS aisle,
    d.customer_code              AS customer_code,
    d.order_type                 AS order_type,
    d.route                      AS route,
    d.pick_cycle                 AS pick_cycle,
    d.pick_wave                  AS pick_wave,
    d.plan_shipment              AS plan_shipment,
    d.ship_date                  AS ship_date,

    -- additive quantities
    d.assign_qty                 AS assign_qty,
    d.order_qty                  AS order_qty,
    d.picked_qty                 AS picked_qty,
    if(p._hit = 1, p.pack_qty, pa.common_pack_qty)                 AS pack_units,
    d.picked_qty * if(p._hit = 1, p.pack_qty, pa.common_pack_qty)  AS picked_units,
    d.pack_cube                  AS pack_cube,
    d.pack_weight                AS pack_weight,
    1                            AS line_count,
    toUInt8(d.update_complete IS NOT NULL AND d.update_complete != '') AS is_complete,

    parseDateTimeBestEffortOrNull(concat(toString(d.maint_date), ' ',
        replaceAll(d.maint_time, '.', ':')))               AS picked_ts,
    parseDateTimeBestEffortOrNull(concat(toString(d.maint_date), ' ',
        replaceAll(d.maint_time, '.', ':')))               AS as_at
FROM ct_master.v_scwt_assign_detail AS d
LEFT JOIN (
    SELECT tenant_id, cpy_cd, item_facl, item_whse, item_owner, item_code, item_pack_code,
           pack_qty, 1 AS _hit
    FROM ct_master.v_item_pack
) AS p
    ON  p.tenant_id      = d.tenant_id
    AND p.cpy_cd         = d.cpy_cd
    AND p.item_facl      = d.item_facl
    AND p.item_whse      = d.item_whse
    AND p.item_owner     = d.item_owner
    AND p.item_code      = d.item_code
    AND p.item_pack_code = d.item_pack_code
LEFT JOIN (
    -- one pack size the item has in every warehouse (none where they disagree)
    SELECT tenant_id, cpy_cd, item_owner, item_code, item_pack_code,
           any(pack_qty) AS common_pack_qty, 1 AS _hit
    FROM ct_master.v_item_pack
    GROUP BY tenant_id, cpy_cd, item_owner, item_code, item_pack_code
    HAVING uniqExact(pack_qty) = 1
) AS pa
    ON  pa.tenant_id      = d.tenant_id
    AND pa.cpy_cd         = d.cpy_cd
    AND pa.item_owner     = d.item_owner
    AND pa.item_code      = d.item_code
    AND pa.item_pack_code = d.item_pack_code;

-- dv_planned_shipment_line — one row per planned shipment line, header
-- attributes repeated under header_ (never summed at this grain).
-- M-045 plan shippers, M-005 scratch (scratched = released - shipped,
-- Daryl 4 Oct), M-047.
--
-- Quantities on the line are UNITS (item_pack_code is 'EA' on 99.9% of rows,
-- confirmed on Cloud 15 Oct 2026). Shippers = units / pack_qty of the item's
-- boh_display_pack (item_master), which is EA (156k items) or SP (42k items).
-- Rule from Daryl, 15 Oct 2026.
-- ship_date is a Date, so measures on this view are daily.
CREATE OR REPLACE VIEW ct_reporting.dv_planned_shipment_line
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
WITH ship_pack AS (
    -- the shipper pack of each item is item_master.boh_display_pack (EA or SP,
    -- Daryl 15 Oct 2026); its pack_qty comes from item_pack. Blank display
    -- pack, missing pack row or pack_qty 0 (237 SP items) fall back to 1 unit.
    SELECT
        m.tenant_id, m.cpy_cd, m.item_facl, m.item_whse, m.item_owner, m.item_code,
        if(m.boh_display_pack IS NULL OR m.boh_display_pack IN ('', ' '), 'EA',
           m.boh_display_pack)                               AS ship_pack_code,
        if(ifNull(p.pack_qty, 0) > 0, p.pack_qty, 1)         AS ship_pack_qty
    FROM ct_master.v_item_master AS m
    LEFT JOIN ct_master.v_item_pack AS p
        ON  p.tenant_id      = m.tenant_id
        AND p.cpy_cd         = m.cpy_cd
        AND p.item_facl      = m.item_facl
        AND p.item_whse      = m.item_whse
        AND p.item_owner     = m.item_owner
        AND p.item_code      = m.item_code
        AND p.item_pack_code = m.boh_display_pack
)
SELECT
    l.tenant_id                  AS tenant_id,
    l.cpy_cd                     AS company_code,
    l.ship_facl                  AS facility_code,
    l.ship_whse                  AS warehouse_code,
    l.plan_shipment              AS plan_shipment,
    l.plan_ship_line             AS plan_ship_line,
    l.line_status                AS line_status_code,
    l.whse_sect                  AS section_code,
    l.customer_code              AS customer_code,
    l.order_number               AS order_number,
    l.order_type                 AS order_type,
    l.fulfilment_type            AS fulfilment_type,
    l.item_owner                 AS item_owner,
    l.item_code                  AS item_code,
    l.item_pack_code             AS line_pack_code,
    dictGet('ct_reporting.item_dict', 'item_desc',
            tuple(l.tenant_id, l.cpy_cd, l.item_owner, l.item_code)) AS item_description,

    -- additive quantities in UNITS, as stored on the line
    l.order_qty                  AS order_units,
    l.accepted_qty               AS accepted_units,
    l.released_qty               AS released_units,
    l.shipped_qty                AS shipped_units,
    greatest(l.released_qty - l.shipped_qty, 0) AS scratched_units,

    -- the same in SHIPPERS (units / pack_qty of the item's boh_display_pack).
    -- A join miss (item not in item_master) gives 0, not NULL, so the guard is
    -- > 0: those lines count as units.
    if(sp.ship_pack_code != '', sp.ship_pack_code, 'EA')             AS ship_pack_code,
    if(sp.ship_pack_qty > 0, sp.ship_pack_qty, 1)                 AS ship_pack_qty,
    l.order_qty    / if(sp.ship_pack_qty > 0, sp.ship_pack_qty, 1) AS order_shippers,
    l.released_qty / if(sp.ship_pack_qty > 0, sp.ship_pack_qty, 1) AS released_shippers,
    l.shipped_qty  / if(sp.ship_pack_qty > 0, sp.ship_pack_qty, 1) AS shipped_shippers,
    greatest(l.released_qty - l.shipped_qty, 0) / if(sp.ship_pack_qty > 0, sp.ship_pack_qty, 1) AS scratched_shippers,

    l.pack_cube                  AS pack_cube,
    1                            AS line_count,
    toUInt8(l.released_qty > 0 AND l.shipped_qty < l.released_qty) AS is_scratched,

    -- header attributes
    h.shipment_status            AS header_shipment_status_code,
    h.ship_to_trader             AS header_ship_to_trader,
    h.trader_type                AS header_trader_type,
    h.route                      AS header_route,
    h.ship_date                  AS ship_date,
    h.sched_ship_time            AS header_sched_ship_time,
    h.carrier                    AS header_carrier,

    parseDateTimeBestEffortOrNull(concat(toString(l.maint_date), ' ',
        replaceAll(l.maint_time, '.', ':')))               AS as_at
FROM ct_master.v_scwt_plan_ship_lin AS l
INNER JOIN ct_master.v_scwt_plan_ship_hdr AS h
    ON  h.tenant_id     = l.tenant_id
    AND h.cpy_cd        = l.cpy_cd
    AND h.ship_facl     = l.ship_facl
    AND h.ship_whse     = l.ship_whse
    AND h.plan_shipment = l.plan_shipment
LEFT JOIN ship_pack AS sp
    ON  sp.tenant_id  = l.tenant_id
    AND sp.cpy_cd     = l.cpy_cd
    AND sp.item_facl  = l.item_facl
    AND sp.item_whse  = l.item_whse
    AND sp.item_owner = l.item_owner
    AND sp.item_code  = l.item_code;

-- dv_cycle_count — one row per perpetual-inventory count (scwt_pi_log grain).
-- Every pi_log row is a perpetual count (Daryl 4 Oct), so no criteria filter.
-- M-055..060: filter measures on is_pick_face / is_reserve; accuracy is
-- is_accurate = entered_qty = before_qty (exact match, no adjustment).
CREATE OR REPLACE VIEW ct_reporting.dv_cycle_count
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    t.tenant_id                  AS tenant_id,
    t.cpy_cd                     AS company_code,
    t.facl                       AS facility_code,
    t.whse                       AS warehouse_code,
    t.task_id                    AS task_id,
    t.sequence_id                AS sequence_id,
    t.task_type                  AS task_type_code,
    t.pi_criteria_id             AS criteria_id,
    t.pi_criteria_type           AS criteria_type_code,
    t.location                   AS location_code,
    loc.whse_sect                AS section_code,
    loc.aisle                    AS aisle,
    loc.slot_type                AS slot_type_code,
    toUInt8(loc.pick_positions > 0)  AS is_pick_face,
    toUInt8(loc.res_positions  > 0)  AS is_reserve,
    t.item_owner                 AS item_owner,
    t.item_code                  AS item_code,
    t.pallet_id                  AS pallet_id,
    t.maint_user                 AS employee_code,
    dictGet('ct_reporting.employee_dict', 'employee_name',
            tuple(t.tenant_id, t.cpy_cd, t.maint_user)) AS employee_name,

    -- additive counts and flags
    t.before_qty                 AS before_qty,
    t.entered_qty                AS entered_qty,
    t.entered_qty - t.before_qty AS variance_qty,
    1                            AS count_count,
    toUInt8(t.entered_qty = t.before_qty)                   AS is_accurate,
    toUInt8(ifNull(t.tolerance_exceeded, '') NOT IN ('', 'N', '0')) AS is_tolerance_exceeded,
    toUInt8(ifNull(t.skipped, '') NOT IN ('', 'N', '0'))    AS is_skipped,

    -- timestamps
    parseDateTimeBestEffortOrNull(concat(toString(t.create_date), ' ',
        replaceAll(ifNull(t.create_time, ''), '.', ':')))   AS created_ts,
    parseDateTimeBestEffortOrNull(concat(toString(t.start_date), ' ',
        replaceAll(ifNull(t.start_time, ''), '.', ':')))    AS started_ts,
    parseDateTimeBestEffortOrNull(concat(toString(t.complete_date), ' ',
        replaceAll(ifNull(t.complete_time, ''), '.', ':'))) AS completed_ts,
    parseDateTimeBestEffortOrNull(concat(toString(t.maint_date), ' ',
        replaceAll(t.maint_time, '.', ':')))                AS as_at
FROM ct_master.v_scwt_pi_log AS t
LEFT JOIN ct_master.v_location AS loc
    ON  loc.tenant_id = t.tenant_id
    AND loc.cpy_cd    = t.cpy_cd
    AND loc.loc_facl  = t.loc_facl
    AND loc.loc_whse  = t.loc_whse
    AND loc.location  = t.location;

-- ============================================================================
-- Status views (AI question card plan 2.2). Each row is a thing that can be late or
-- behind, with the comparison already made and the parameters it was judged by, so an
-- AI question step -- or a person -- is a plain SELECT with a WHERE. Time-relative
-- flags ("late now") are left to the query, which knows the board's Date: compare with
-- {date:Date} / {now:DateTime}.
-- ============================================================================

-- dv_receipt_due -- one row per receipt (PR): scheduled vs arrived, expected vs received.
-- is_late_arrival: arrived later than the arrival tolerance after the schedule.
-- variance_rag: a completed receipt judged by receipt_variance_amber_pct / _red_pct;
-- '' while those are not set or the receipt is not complete. CSnx writes 1980-01-01
-- for a truck that has not arrived.
CREATE OR REPLACE VIEW ct_reporting.dv_receipt_due
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    tenant_id, company_code, facility_code, warehouse_code, receipt_no,
    booking_id, trader_code, status_code, scheduled_date, scheduled_ts, arrived_ts,
    expected_qty, received_qty, planned_pallets, received_pallets, line_count,
    toUInt8(arrived_ts IS NOT NULL)                                AS is_arrived,
    toUInt8(status_code = 'C')                                     AS is_complete,
    if(arrived_ts IS NULL OR scheduled_ts IS NULL, NULL,
       dateDiff('minute', scheduled_ts, arrived_ts))               AS minutes_late,
    arrival_tolerance_min,
    toUInt8(arrived_ts IS NOT NULL AND scheduled_ts IS NOT NULL AND arrival_tolerance_min IS NOT NULL
            AND dateDiff('minute', scheduled_ts, arrived_ts) > arrival_tolerance_min) AS is_late_arrival,
    if(expected_qty > 0, round(100 * (received_qty - expected_qty) / expected_qty, 1), NULL) AS variance_pct,
    variance_amber_pct, variance_red_pct,
    multiIf(status_code != 'C' OR expected_qty <= 0 OR variance_red_pct IS NULL, '',
            abs(100 * (received_qty - expected_qty) / expected_qty) >= variance_red_pct, 'red',
            variance_amber_pct IS NOT NULL
              AND abs(100 * (received_qty - expected_qty) / expected_qty) >= variance_amber_pct, 'amber',
            'green')                                               AS variance_rag,
    1                                                              AS receipt_count
FROM
(
    SELECT
        l.tenant_id                                  AS tenant_id,
        l.company_code                               AS company_code,
        l.facility_code                              AS facility_code,
        l.warehouse_code                             AS warehouse_code,
        l.receipt_no                                 AS receipt_no,
        any(l.header_booking_id)                     AS booking_id,
        any(l.header_from_trader)                    AS trader_code,
        any(l.header_status_code)                    AS status_code,
        any(l.header_scheduled_date)                 AS scheduled_date,
        any(l.header_scheduled_ts)                   AS scheduled_ts,
        -- CSnx writes 1980-01-01 for "not arrived"
        if(any(l.header_truck_arrived_ts) < toDateTime('1990-01-01 00:00:00'), NULL,
           any(l.header_truck_arrived_ts))           AS arrived_ts,
        sum(l.expected_qty)                          AS expected_qty,
        sum(l.received_qty)                          AS received_qty,
        sum(l.planned_pallets)                       AS planned_pallets,
        sum(l.received_pallets_calc)                 AS received_pallets,
        count()                                      AS line_count,
        coalesce(dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(l.tenant_id, l.facility_code, '', 'arrival_tolerance_min')),
                 dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(l.tenant_id, '', '', 'arrival_tolerance_min')))      AS arrival_tolerance_min,
        coalesce(dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(l.tenant_id, l.facility_code, '', 'receipt_variance_amber_pct')),
                 dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(l.tenant_id, '', '', 'receipt_variance_amber_pct'))) AS variance_amber_pct,
        coalesce(dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(l.tenant_id, l.facility_code, '', 'receipt_variance_red_pct')),
                 dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(l.tenant_id, '', '', 'receipt_variance_red_pct')))   AS variance_red_pct
    FROM ct_reporting.dv_receipt_line AS l
    GROUP BY l.tenant_id, l.company_code, l.facility_code, l.warehouse_code, l.receipt_no
);

-- dv_shipment_due -- one row per planned shipment and ship date: lines and units
-- released, shipped and not (yet) shipped. lines_open / is_closed: a line with units
-- released and not shipped. On the ship date that is work still to do; once the day
-- is over it is a short-ship or scratch, not a late shipment -- CSnx has no
-- shipment-complete status or ship time here to tell lateness from a short.
-- carrier_cutoff_min (minutes after midnight) is the carrier_cutoff parameter for the
-- shipment's carrier, else for every carrier; NULL when not set. CSnx's scheduled ship
-- time is 00:00 on every line, so the ship date is the deadline until it is filled.
CREATE OR REPLACE VIEW ct_reporting.dv_shipment_due
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    tenant_id, company_code, facility_code, warehouse_code, plan_shipment, ship_date,
    customer_code, route, carrier, status_code,
    lines, lines_shipped, lines_scratched, released_units, shipped_units,
    released_units - shipped_units                                    AS remaining_units,
    lines_open,
    if(released_units > 0, round(100 * shipped_units / released_units, 1), NULL) AS pct_shipped,
    toUInt8(lines_open = 0)                                           AS is_closed,
    carrier_cutoff_min,
    1                                                                 AS shipment_count
FROM
(
    SELECT
        s.tenant_id                         AS tenant_id,
        s.company_code                      AS company_code,
        s.facility_code                     AS facility_code,
        s.warehouse_code                    AS warehouse_code,
        s.plan_shipment                     AS plan_shipment,
        s.ship_date                         AS ship_date,
        any(s.customer_code)                AS customer_code,
        any(s.header_route)                 AS route,
        any(s.header_carrier)               AS carrier,
        any(s.header_shipment_status_code)  AS status_code,
        count()                             AS lines,
        countIf(s.released_units > 0 AND s.shipped_units >= s.released_units) AS lines_shipped,
        countIf(s.is_scratched = 1)         AS lines_scratched,
        countIf(s.released_units > s.shipped_units) AS lines_open,
        sum(s.released_units)               AS released_units,
        sum(s.shipped_units)                AS shipped_units,
        coalesce(dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(s.tenant_id, s.facility_code, any(s.header_carrier), 'carrier_cutoff')),
                 dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(s.tenant_id, '', any(s.header_carrier), 'carrier_cutoff')),
                 dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(s.tenant_id, s.facility_code, '', 'carrier_cutoff')),
                 dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(s.tenant_id, '', '', 'carrier_cutoff'))) AS carrier_cutoff_min
    FROM ct_reporting.dv_planned_shipment_line AS s
    GROUP BY s.tenant_id, s.company_code, s.facility_code, s.warehouse_code, s.plan_shipment, s.ship_date
);

-- dv_putaway_backlog -- one row per open putaway task, with the age and backlog levels
-- it is judged by (putaway_age_*_min, putaway_backlog_*; NULL when not set). The wait
-- is dateDiff('minute', created_ts, {now:DateTime}) in the query.
CREATE OR REPLACE VIEW ct_reporting.dv_putaway_backlog
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    t.tenant_id                  AS tenant_id,
    t.company_code               AS company_code,
    t.facility_code              AS facility_code,
    t.warehouse_code             AS warehouse_code,
    t.task_id                    AS task_id,
    t.task_status_code           AS task_status_code,
    t.item_owner                 AS item_owner,
    t.item_code                  AS item_code,
    t.from_location              AS from_location,
    t.to_location                AS to_location,
    t.employee_code              AS employee_code,
    t.created_ts                 AS created_ts,
    t.started_ts                 AS started_ts,
    t.pallet_qty                 AS pallet_qty,
    coalesce(dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, t.facility_code, '', 'putaway_age_amber_min')),
             dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, '', '', 'putaway_age_amber_min'))) AS age_amber_min,
    coalesce(dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, t.facility_code, '', 'putaway_age_red_min')),
             dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, '', '', 'putaway_age_red_min'))) AS age_red_min,
    coalesce(dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, t.facility_code, '', 'putaway_backlog_amber')),
             dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, '', '', 'putaway_backlog_amber'))) AS backlog_amber_pallets,
    coalesce(dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, t.facility_code, '', 'putaway_backlog_red')),
             dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, '', '', 'putaway_backlog_red'))) AS backlog_red_pallets,
    1                            AS task_count
FROM ct_reporting.dv_task AS t
WHERE t.task_type_code = 'P' AND t.is_open = 1;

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
