-- object: ct_reporting.dv_receipt_line
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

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
