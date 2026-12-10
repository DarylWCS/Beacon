-- object: ct_plan.dv_capacity_day
-- kind: view

-- CSNX-15534 Part 1. ClickHouse Cloud, service AWS Control Tower Metric Dev. Written 13 Nov 2026.
-- New view. One row per warehouse, capacity key and calendar date, with the value in force on that date.
-- The most specific row wins (warehouse, then facility, then company, then all companies); within a level the latest effective_from on or before the date.
-- No row for dates before the first value. Calendar runs 1 Jan 2023 to 31 Dec 2031 (dv_calendar).

CREATE OR REPLACE VIEW ct_reporting.dv_capacity_day
DEFINER = default SQL SECURITY DEFINER
AS
SELECT
    w.tenant_id AS tenant_id,
    w.company_code AS company_code,
    w.facility_code AS facility_code,
    w.warehouse_code AS warehouse_code,
    w.warehouse_key AS warehouse_key,
    p.key AS capacity_key,
    c.calendar_date AS capacity_date,
    argMax(p.value_num, (p.level_rank, p.effective_from)) AS capacity_value,
    argMax(p.unit, (p.level_rank, p.effective_from)) AS unit,
    argMax(p.effective_from, (p.level_rank, p.effective_from)) AS effective_from,
    argMax(p.value_level, (p.level_rank, p.effective_from)) AS value_level,
    any(c.is_weekend) AS is_weekend
FROM ct_reporting.dv_warehouse AS w
INNER JOIN
(
    SELECT
        tenant_id, company_code, facility_code, warehouse_code, key, value_num, toString(unit) AS unit, effective_from,
        multiIf(warehouse_code != '', 'warehouse', facility_code != '', 'facility', company_code != '', 'company', 'all companies') AS value_level,
        toUInt8(multiIf(warehouse_code != '', 4, facility_code != '', 2, 0) + (company_code != '')) AS level_rank
    FROM ct_plan.parameter_values FINAL
    WHERE (is_deleted = 0) AND (carrier_code = '')
      AND (key IN ('receiving_capacity_per_day', 'picking_capacity_per_day', 'container_receiving_capacity_per_day', 'target_lead_time_days'))
) AS p ON p.tenant_id = w.tenant_id
INNER JOIN ct_reporting.dv_calendar AS c ON c.calendar_date >= p.effective_from
WHERE ((p.company_code = '') OR (p.company_code = w.company_code))
  AND ((p.facility_code = '') OR (p.facility_code = w.facility_code))
  AND ((p.warehouse_code = '') OR (p.warehouse_code = w.warehouse_code))
GROUP BY w.tenant_id, w.company_code, w.facility_code, w.warehouse_code, w.warehouse_key, p.key, c.calendar_date;
