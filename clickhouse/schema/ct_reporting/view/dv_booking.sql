-- object: ct_reporting.dv_booking
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

-- dv_booking — one row per inbound booking. Feeds planned-receiving and
-- arrived-on-time detail (M-032, M-069).
CREATE OR REPLACE VIEW ct_reporting.dv_booking
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    t.tenant_id                  AS tenant_id,
    t.cpy_cd                     AS company_code,
    t.facl                       AS facility_code,
    t.whse                       AS warehouse_code,
    t.booking_id                 AS booking_id,
    t.trader_code                AS trader_code,
    t.trader_type                AS trader_type_code,
    t.trader_name                AS trader_name,
    t.schedule_date              AS scheduled_date,
    parseDateTimeBestEffortOrNull(concat(toString(t.schedule_date), ' ',
        replaceAll(ifNull(t.schedule_time, ''), '.', ':'))) AS scheduled_ts,
    parseDateTimeBestEffortOrNull(concat(toString(t.truck_arrive_date), ' ',
        replaceAll(ifNull(t.truck_arrive_time, ''), '.', ':'))) AS truck_arrived_ts,
    -- additive planned volumes
    t.total_prs                  AS planned_receipts,
    t.total_pallets              AS planned_pallets,
    1                            AS booking_count,
    toUInt8(t.truck_arrive_date IS NOT NULL
        AND t.truck_arrive_date > toDate('1980-01-01')) AS is_arrived,
    -- M-069: arrived no later than the scheduled time plus the arrival tolerance; an
    -- early truck is on time (Daryl, 3 Nov 2026, CSNX-15278). The tolerance is the
    -- parameter arrival_tolerance_min (seeded at 30, the literal this used to be); 30
    -- still stands in if the parameter is deleted.
    toUInt8(t.truck_arrive_date > toDate('1980-01-01')
        AND (dateDiff('minute',
            parseDateTimeBestEffortOrNull(concat(toString(t.schedule_date), ' ',
                replaceAll(ifNull(t.schedule_time, ''), '.', ':'))),
            parseDateTimeBestEffortOrNull(concat(toString(t.truck_arrive_date), ' ',
                replaceAll(ifNull(t.truck_arrive_time, ''), '.', ':')))))
            <= coalesce(dictGetOrNull('ct_reporting.param_dict', 'value_num',
                            tuple(t.tenant_id, t.facl, '', 'arrival_tolerance_min')),
                        dictGetOrNull('ct_reporting.param_dict', 'value_num',
                            tuple(t.tenant_id, '', '', 'arrival_tolerance_min')), 30)) AS is_on_time,
    parseDateTimeBestEffortOrNull(concat(toString(t.maint_date), ' ',
        replaceAll(t.maint_time, '.', ':')))         AS as_at
FROM ct_master.v_scwt_booking AS t;
