-- DESIGN OF RECORD (2026-10-19): the objects in this file are also in clickhouse/schema/,
-- one file per object, which the schema manager (ct-config -> Schema) checks every server
-- against. Change both until the numbered steps become wrappers (schema manager plan, Phase 4).

-- ============================================================================
-- Control Tower for Clicks -- reporting build, step 30
-- dv_calendar -- the one date dimension for the estate
--
-- Every prior-year measure maps through same_date_last_year; every card
-- bucketing by week uses one definition of a week (ISO). This is the only
-- exposed view with no tenant data, hence no definer clause and no tenant
-- predicate -- it is the single whitelisted exception (View Layer Spec 7.3).
-- ============================================================================

CREATE OR REPLACE VIEW ct_reporting.dv_calendar AS
SELECT
    d                                        AS calendar_date,
    toDayOfMonth(d)                          AS day_of_month,
    toISOWeek(d)                             AS iso_week,
    toStartOfWeek(d, 1)                      AS week_start_date,
    toStartOfMonth(d)                        AS month_start_date,
    formatDateTime(d, '%Y-%m')               AS year_month,
    toQuarter(d)                             AS quarter,
    toYear(d)                                AS year,
    dateName('weekday', d)                   AS day_name,
    if(toDayOfWeek(d) >= 6, 1, 0)            AS is_weekend,
    d - INTERVAL 1 YEAR                      AS same_date_last_year
FROM
(
    SELECT toDate('2023-01-01') + number AS d
    FROM numbers(toUInt32(toDate('2031-12-31') - toDate('2023-01-01')) + 1)
);
