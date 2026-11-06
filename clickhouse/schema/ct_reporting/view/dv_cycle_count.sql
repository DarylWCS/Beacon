-- object: ct_reporting.dv_cycle_count
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

-- dv_cycle_count — one row per perpetual-inventory count (scwt_pi_log grain).
-- Every pi_log row is a perpetual count (Daryl 4 Oct), so no criteria filter.
-- M-055..060: filter measures on is_pick_face / is_reserve; accuracy is
-- is_accurate: entered_qty is in the counted pack (item_pack_code) and before_qty is in
-- units, so a count is accurate when entered_qty x pack qty = before_qty (exact match).
-- The pack is the item's own facility/warehouse pack; no pack row means pack qty 1.
-- variance_qty is in units (4 Nov 2026, FRD v1.5 step 6).
-- Recount rule (Daryl 5 Nov 2026, M-059/M-060): a first count (PI1) with no recount must
-- match. If the slot was recounted (a PI2 task for the same facility, warehouse, location
-- and pi_criteria_id), the recount decides: every PI2 line must match. The PI log is not
-- the net result; PI1 rows keep what was first entered. is_recounted flags PI1 lines on a
-- recounted slot; is_final_accurate holds the deciding result (PI2 lines keep their own).
CREATE OR REPLACE VIEW ct_reporting.dv_cycle_count
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
WITH lines AS (
    SELECT
        t.tenant_id                                   AS tenant_id,
        t.cpy_cd                                      AS company_code,
        t.facl                                        AS facility_code,
        t.whse                                        AS warehouse_code,
        t.task_id                                     AS task_id,
        t.sequence_id                                 AS sequence_id,
        t.task_type                                   AS task_type_code,
        t.pi_criteria_id                              AS criteria_id,
        t.pi_criteria_type                            AS criteria_type_code,
        t.location                                    AS location_code,
        loc.whse_sect                                 AS section_code,
        loc.aisle                                     AS aisle,
        loc.slot_type                                 AS slot_type_code,
        toUInt8(loc.pick_positions > 0)               AS is_pick_face,
        toUInt8(loc.res_positions > 0)                AS is_reserve,
        t.item_owner                                  AS item_owner,
        t.item_code                                   AS item_code,
        t.item_pack_code                              AS pack_code,
        if(p._hit = 1, p.pack_qty, 1)                 AS pack_units,
        t.pallet_id                                   AS pallet_id,
        t.maint_user                                  AS employee_code,
        dictGet('ct_reporting.employee_dict', 'employee_name', tuple(t.tenant_id, t.cpy_cd, t.maint_user)) AS employee_name,
        t.before_qty                                  AS before_qty,
        t.entered_qty                                 AS entered_qty,
        toInt64(t.entered_qty) * if(p._hit = 1, p.pack_qty, 1)                       AS entered_units,
        toInt64(t.entered_qty) * if(p._hit = 1, p.pack_qty, 1) - t.before_qty       AS variance_qty,
        1                                             AS count_count,
        toUInt8(toInt64(t.entered_qty) * if(p._hit = 1, p.pack_qty, 1) = t.before_qty) AS is_accurate,
        toUInt8(ifNull(t.tolerance_exceeded, '') NOT IN ('', 'N', '0')) AS is_tolerance_exceeded,
        toUInt8(ifNull(t.skipped, '') NOT IN ('', 'N', '0'))            AS is_skipped,
        parseDateTimeBestEffortOrNull(concat(toString(t.create_date), ' ', replaceAll(ifNull(t.create_time, ''), '.', ':')))     AS created_ts,
        parseDateTimeBestEffortOrNull(concat(toString(t.start_date), ' ', replaceAll(ifNull(t.start_time, ''), '.', ':')))       AS started_ts,
        parseDateTimeBestEffortOrNull(concat(toString(t.complete_date), ' ', replaceAll(ifNull(t.complete_time, ''), '.', ':'))) AS completed_ts,
        parseDateTimeBestEffortOrNull(concat(toString(t.maint_date), ' ', replaceAll(t.maint_time, '.', ':')))                  AS as_at
    FROM ct_master.v_scwt_pi_log AS t
    LEFT JOIN ct_master.v_location AS loc
        ON  loc.tenant_id = t.tenant_id
        AND loc.cpy_cd    = t.cpy_cd
        AND loc.loc_facl  = t.loc_facl
        AND loc.loc_whse  = t.loc_whse
        AND loc.location  = t.location
    LEFT JOIN (
        SELECT tenant_id, cpy_cd, item_facl, item_whse, item_owner, item_code, item_pack_code, pack_qty, 1 AS _hit
        FROM ct_master.v_item_pack
    ) AS p
        ON  p.tenant_id      = t.tenant_id
        AND p.cpy_cd         = t.cpy_cd
        AND p.item_facl      = t.item_facl
        AND p.item_whse      = t.item_whse
        AND p.item_owner     = t.item_owner
        AND p.item_code      = t.item_code
        AND p.item_pack_code = t.item_pack_code
),
recount AS (
    SELECT tenant_id, company_code, facility_code, warehouse_code, location_code, criteria_id,
           min(is_accurate) AS recount_accurate,
           1                AS _rc
    FROM lines
    WHERE task_type_code = 'PI2' AND is_skipped = 0
    GROUP BY tenant_id, company_code, facility_code, warehouse_code, location_code, criteria_id
)
SELECT
    l.*,
    toUInt8(l.task_type_code = 'PI1' AND r._rc = 1)                              AS is_recounted,
    toUInt8(if(l.task_type_code = 'PI1' AND r._rc = 1, r.recount_accurate, l.is_accurate)) AS is_final_accurate
FROM lines AS l
LEFT JOIN recount AS r
    ON  r.tenant_id      = l.tenant_id
    AND r.company_code   = l.company_code
    AND r.facility_code  = l.facility_code
    AND r.warehouse_code = l.warehouse_code
    AND r.location_code  = l.location_code
    AND r.criteria_id    = l.criteria_id;
