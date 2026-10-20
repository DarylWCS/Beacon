-- object: ct_reporting.dv_planned_shipment_line
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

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
