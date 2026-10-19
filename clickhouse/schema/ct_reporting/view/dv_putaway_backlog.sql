-- object: ct_reporting.dv_putaway_backlog
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

-- dv_putaway_backlog -- one row per open putaway task, with the age and backlog levels
-- it is judged by (putaway_age_*_min, putaway_backlog_*; NULL when not set). The wait
-- is dateDiff('minute', created_ts, {now:DateTime}) in the query.
CREATE OR REPLACE VIEW ct_reporting.dv_putaway_backlog
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    t.tenant_id                  AS tenant_id,
    t.company_code               AS company_code,
    t.facility_code              AS facility_code,
    t.warehouse_code             AS warehouse_code,
    t.task_id                    AS task_id,
    t.task_status_code           AS task_status_code,
    t.item_owner                 AS item_owner,
    t.item_code                  AS item_code,
    t.from_location              AS from_location,
    t.to_location                AS to_location,
    t.employee_code              AS employee_code,
    t.created_ts                 AS created_ts,
    t.started_ts                 AS started_ts,
    t.pallet_qty                 AS pallet_qty,
    coalesce(dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, t.facility_code, '', 'putaway_age_amber_min')),
             dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, '', '', 'putaway_age_amber_min'))) AS age_amber_min,
    coalesce(dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, t.facility_code, '', 'putaway_age_red_min')),
             dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, '', '', 'putaway_age_red_min'))) AS age_red_min,
    coalesce(dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, t.facility_code, '', 'putaway_backlog_amber')),
             dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, '', '', 'putaway_backlog_amber'))) AS backlog_amber_pallets,
    coalesce(dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, t.facility_code, '', 'putaway_backlog_red')),
             dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(t.tenant_id, '', '', 'putaway_backlog_red'))) AS backlog_red_pallets,
    1                            AS task_count
FROM ct_reporting.dv_task AS t
WHERE t.task_type_code = 'P' AND t.is_open = 1;
