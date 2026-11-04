-- object: ct_reporting.dv_location
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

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
    -- 2026-11-03 (CSNX-15279): item_pickslot.pick_slot can carry a trailing
    -- space (769 rows), so trim both sides of the join
    SELECT DISTINCT tenant_id, cpy_cd, loc_facl, loc_whse, trimRight(pick_slot) AS slot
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
    toUInt8(i.slot != '')                   AS has_item_assigned,
    toUInt8(p.current_location != '')       AS has_pallet,
    1                            AS location_count,
    toDate(now())                AS as_at,
    (SELECT d FROM latest_snapshot) AS snapshot_date
FROM ct_master.v_location AS l
LEFT JOIN slots_with_item AS i
    ON  i.tenant_id = l.tenant_id AND i.cpy_cd = l.cpy_cd
    AND i.loc_facl  = l.loc_facl  AND i.loc_whse = l.loc_whse
    AND i.slot      = trimRight(l.location)
LEFT JOIN slots_with_pallet AS p
    ON  p.tenant_id = l.tenant_id AND p.cpy_cd = l.cpy_cd
    AND p.facl      = l.loc_facl  AND p.whse   = l.loc_whse
    -- warehouse 02's location codes are stored padded (D15)
    AND p.current_location = trimRight(l.location);
