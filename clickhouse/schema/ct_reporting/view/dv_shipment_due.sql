-- object: ct_reporting.dv_shipment_due
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

-- dv_shipment_due -- one row per planned shipment and ship date: lines and units
-- released, shipped and not (yet) shipped. lines_open / is_closed: a line with units
-- released and not shipped. On the ship date that is work still to do; once the day
-- is over it is a short-ship or scratch, not a late shipment -- CSnx has no
-- shipment-complete status or ship time here to tell lateness from a short.
-- carrier_cutoff_min (minutes after midnight) is the carrier_cutoff parameter for the
-- shipment's carrier, else for every carrier; NULL when not set. CSnx's scheduled ship
-- time is 00:00 on every line, so the ship date is the deadline until it is filled.
CREATE OR REPLACE VIEW ct_reporting.dv_shipment_due
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    tenant_id, company_code, facility_code, warehouse_code, plan_shipment, ship_date,
    customer_code, route, carrier, status_code,
    lines, lines_shipped, lines_scratched, released_units, shipped_units,
    released_units - shipped_units                                    AS remaining_units,
    lines_open,
    if(released_units > 0, round(100 * shipped_units / released_units, 1), NULL) AS pct_shipped,
    toUInt8(lines_open = 0)                                           AS is_closed,
    carrier_cutoff_min,
    1                                                                 AS shipment_count
FROM
(
    SELECT
        s.tenant_id                         AS tenant_id,
        s.company_code                      AS company_code,
        s.facility_code                     AS facility_code,
        s.warehouse_code                    AS warehouse_code,
        s.plan_shipment                     AS plan_shipment,
        s.ship_date                         AS ship_date,
        any(s.customer_code)                AS customer_code,
        any(s.header_route)                 AS route,
        any(s.header_carrier)               AS carrier,
        any(s.header_shipment_status_code)  AS status_code,
        count()                             AS lines,
        countIf(s.released_units > 0 AND s.shipped_units >= s.released_units) AS lines_shipped,
        countIf(s.is_scratched = 1)         AS lines_scratched,
        countIf(s.released_units > s.shipped_units) AS lines_open,
        sum(s.released_units)               AS released_units,
        sum(s.shipped_units)                AS shipped_units,
        coalesce(dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(s.tenant_id, s.facility_code, any(s.header_carrier), 'carrier_cutoff')),
                 dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(s.tenant_id, '', any(s.header_carrier), 'carrier_cutoff')),
                 dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(s.tenant_id, s.facility_code, '', 'carrier_cutoff')),
                 dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(s.tenant_id, '', '', 'carrier_cutoff'))) AS carrier_cutoff_min
    FROM ct_reporting.dv_planned_shipment_line AS s
    GROUP BY s.tenant_id, s.company_code, s.facility_code, s.warehouse_code, s.plan_shipment, s.ship_date
);
