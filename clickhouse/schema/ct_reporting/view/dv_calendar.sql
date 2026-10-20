-- object: ct_reporting.dv_calendar
-- kind: view
-- source: scripts/clickhouse/reporting/reporting_30_calendar.sql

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
