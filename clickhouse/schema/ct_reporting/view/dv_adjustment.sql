-- object: ct_reporting.dv_adjustment
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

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
