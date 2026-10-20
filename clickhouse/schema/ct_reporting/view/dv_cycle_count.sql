-- object: ct_reporting.dv_cycle_count
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

-- dv_cycle_count — one row per perpetual-inventory count (scwt_pi_log grain).
-- Every pi_log row is a perpetual count (Daryl 4 Oct), so no criteria filter.
-- M-055..060: filter measures on is_pick_face / is_reserve; accuracy is
-- is_accurate = entered_qty = before_qty (exact match, no adjustment).
CREATE OR REPLACE VIEW ct_reporting.dv_cycle_count
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    t.tenant_id                  AS tenant_id,
    t.cpy_cd                     AS company_code,
    t.facl                       AS facility_code,
    t.whse                       AS warehouse_code,
    t.task_id                    AS task_id,
    t.sequence_id                AS sequence_id,
    t.task_type                  AS task_type_code,
    t.pi_criteria_id             AS criteria_id,
    t.pi_criteria_type           AS criteria_type_code,
    t.location                   AS location_code,
    loc.whse_sect                AS section_code,
    loc.aisle                    AS aisle,
    loc.slot_type                AS slot_type_code,
    toUInt8(loc.pick_positions > 0)  AS is_pick_face,
    toUInt8(loc.res_positions  > 0)  AS is_reserve,
    t.item_owner                 AS item_owner,
    t.item_code                  AS item_code,
    t.pallet_id                  AS pallet_id,
    t.maint_user                 AS employee_code,
    dictGet('ct_reporting.employee_dict', 'employee_name',
            tuple(t.tenant_id, t.cpy_cd, t.maint_user)) AS employee_name,

    -- additive counts and flags
    t.before_qty                 AS before_qty,
    t.entered_qty                AS entered_qty,
    t.entered_qty - t.before_qty AS variance_qty,
    1                            AS count_count,
    toUInt8(t.entered_qty = t.before_qty)                   AS is_accurate,
    toUInt8(ifNull(t.tolerance_exceeded, '') NOT IN ('', 'N', '0')) AS is_tolerance_exceeded,
    toUInt8(ifNull(t.skipped, '') NOT IN ('', 'N', '0'))    AS is_skipped,

    -- timestamps
    parseDateTimeBestEffortOrNull(concat(toString(t.create_date), ' ',
        replaceAll(ifNull(t.create_time, ''), '.', ':')))   AS created_ts,
    parseDateTimeBestEffortOrNull(concat(toString(t.start_date), ' ',
        replaceAll(ifNull(t.start_time, ''), '.', ':')))    AS started_ts,
    parseDateTimeBestEffortOrNull(concat(toString(t.complete_date), ' ',
        replaceAll(ifNull(t.complete_time, ''), '.', ':'))) AS completed_ts,
    parseDateTimeBestEffortOrNull(concat(toString(t.maint_date), ' ',
        replaceAll(t.maint_time, '.', ':')))                AS as_at
FROM ct_master.v_scwt_pi_log AS t
LEFT JOIN ct_master.v_location AS loc
    ON  loc.tenant_id = t.tenant_id
    AND loc.cpy_cd    = t.cpy_cd
    AND loc.loc_facl  = t.loc_facl
    AND loc.loc_whse  = t.loc_whse
    AND loc.location  = t.location;
