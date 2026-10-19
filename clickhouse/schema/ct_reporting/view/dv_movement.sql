-- object: ct_reporting.dv_movement
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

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
