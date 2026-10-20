-- object: ct_reporting.dv_item
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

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
