-- object: ct_reporting.dv_shipment_line
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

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
