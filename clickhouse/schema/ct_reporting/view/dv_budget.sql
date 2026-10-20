-- object: ct_reporting.dv_budget
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

-- dv_budget — one row per budget per calendar day (budgets spec D3).
-- Budgets are keyed in at day, week or month grain in ct-config
-- (ct_config.budgets) and copied by ct-api to ct_plan.budget_values. A month
-- row is spread over its days, a week row over seven, a day row stands as it
-- is. Every day takes value / days truncated to 4 places and the last day the
-- remainder, so the days of a period always sum to exactly what was keyed
-- (plan B1). Days are generated here, not joined to dv_calendar, so no budget
-- falls off the end of the calendar (B2). Calendar days, not working days
-- (D4): a weekday-only spread would change n_days and the slice only.
-- Measures on this view are daily. budget_value is additive over every
-- dimension; period_budget_value is the keyed value repeated on every day, for
-- display only, and must never be summed. sum(is_period_first_day) counts
-- budgets. The ClickHouse copy's version and id columns are left out: they are
-- sync machinery, not reporting columns.
CREATE OR REPLACE VIEW ct_reporting.dv_budget
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    b.tenant_id                  AS tenant_id,
    b.company_code               AS company_code,
    b.facility_code              AS facility_code,
    b.warehouse_code             AS warehouse_code,
    b.section_code               AS section_code,
    b.activity_code              AS activity_code,
    b.period_type                AS period_type,
    b.period_start               AS period_start,
    b.period_start + b.day_index AS budget_date,
    if(b.day_index = b.n_days - 1,
       b.keyed - b.slice * (b.n_days - 1),
       b.slice)                  AS budget_value,
    b.keyed                      AS period_budget_value,
    toUInt8(b.day_index = 0)     AS is_period_first_day
FROM
(
    SELECT
        tenant_id, company_code, facility_code, warehouse_code, section_code,
        activity_code, period_type, period_start,
        budget_value                                         AS keyed,
        toUInt16(multiIf(period_type = 'month', toDayOfMonth(toLastDayOfMonth(period_start)),
                         period_type = 'week',  7,
                         1))                                 AS n_days,
        toDecimal64(budget_value / n_days, 4)                AS slice,
        arrayJoin(range(n_days))                             AS day_index
    FROM ct_plan.budget_values FINAL
    WHERE is_deleted = 0
) AS b;
