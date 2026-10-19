-- object: ct_reporting.dv_inventory_position
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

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
