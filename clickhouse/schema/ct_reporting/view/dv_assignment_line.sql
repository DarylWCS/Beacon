-- object: ct_reporting.dv_assignment_line
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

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
-- work_type, work_sub_type and assignment_created_date come from the assignment
-- header (repicks are work_type SLT, work_sub_type R: M-082, M-084; 4 Nov 2026).
CREATE OR REPLACE VIEW ct_reporting.dv_assignment_line
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    d.tenant_id                AS tenant_id,
    d.cpy_cd                   AS company_code,
    d.facl                     AS facility_code,
    d.whse                     AS warehouse_code,
    d.assignment               AS assignment_id,
    d.wad_seq                  AS assignment_line,
    h.work_type                AS work_type,
    h.work_sub_type            AS work_sub_type,
    h.create_date              AS assignment_created_date,
    d.item_owner               AS item_owner,
    d.item_code                AS item_code,
    d.item_pack_code           AS pack_code,
    dictGet('ct_reporting.item_dict', 'item_desc', tuple(d.tenant_id, d.cpy_cd, d.item_owner, d.item_code)) AS item_description,
    d.from_slot                AS pick_slot,
    dictGet('ct_reporting.location_dict', 'whse_sect', tuple(d.tenant_id, d.cpy_cd, d.loc_facl, d.loc_whse, d.from_slot)) AS section_code,
    d.from_aisle               AS aisle,
    d.customer_code            AS customer_code,
    d.order_type               AS order_type,
    d.route                    AS route,
    d.pick_cycle               AS pick_cycle,
    d.pick_wave                AS pick_wave,
    d.plan_shipment            AS plan_shipment,
    d.ship_date                AS ship_date,
    d.assign_qty               AS assign_qty,
    d.order_qty                AS order_qty,
    d.picked_qty               AS picked_qty,
    if(p._hit = 1, p.pack_qty, pa.common_pack_qty)                 AS pack_units,
    d.picked_qty * if(p._hit = 1, p.pack_qty, pa.common_pack_qty)  AS picked_units,
    d.pack_cube                AS pack_cube,
    d.pack_weight              AS pack_weight,
    1                          AS line_count,
    toUInt8((d.update_complete IS NOT NULL) AND (d.update_complete != '')) AS is_complete,
    parseDateTimeBestEffortOrNull(concat(toString(d.maint_date), ' ', replaceAll(d.maint_time, '.', ':'))) AS picked_ts,
    parseDateTimeBestEffortOrNull(concat(toString(d.maint_date), ' ', replaceAll(d.maint_time, '.', ':'))) AS as_at
FROM ct_master.v_scwt_assign_detail AS d
LEFT JOIN (
    SELECT tenant_id, cpy_cd, facl, whse, assignment, any(work_type) AS work_type,
           any(work_sub_type) AS work_sub_type, any(create_date) AS create_date
    FROM ct_master.v_scwt_assign_header
    GROUP BY tenant_id, cpy_cd, facl, whse, assignment
) AS h
    ON  h.tenant_id  = d.tenant_id
    AND h.cpy_cd     = d.cpy_cd
    AND h.facl       = d.facl
    AND h.whse       = d.whse
    AND h.assignment = d.assignment
LEFT JOIN (
    SELECT tenant_id, cpy_cd, item_facl, item_whse, item_owner, item_code, item_pack_code, pack_qty, 1 AS _hit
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
    SELECT tenant_id, cpy_cd, item_owner, item_code, item_pack_code, any(pack_qty) AS common_pack_qty, 1 AS _hit
    FROM ct_master.v_item_pack
    GROUP BY tenant_id, cpy_cd, item_owner, item_code, item_pack_code
    HAVING uniqExact(pack_qty) = 1
) AS pa
    ON  pa.tenant_id      = d.tenant_id
    AND pa.cpy_cd         = d.cpy_cd
    AND pa.item_owner     = d.item_owner
    AND pa.item_code      = d.item_code
    AND pa.item_pack_code = d.item_pack_code;
