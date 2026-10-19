-- object: ct_reporting.dv_pallet_position
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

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
