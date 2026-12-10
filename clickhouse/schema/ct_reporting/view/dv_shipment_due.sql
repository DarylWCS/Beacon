-- object: ct_reporting.dv_shipment_due
-- kind: view

CREATE OR REPLACE VIEW ct_reporting.dv_shipment_due
DEFINER = default SQL SECURITY DEFINER
AS
SELECT
    tenant_id, company_code, facility_code, warehouse_code, plan_shipment, ship_date, customer_code, route, carrier, status_code,
    lines, lines_shipped, lines_scratched, released_units, shipped_units,
    released_units - shipped_units AS remaining_units,
    lines_open,
    if(released_units > 0, round((100 * shipped_units) / released_units, 1), NULL) AS pct_shipped,
    toUInt8(lines_open = 0) AS is_closed,
    carrier_cutoff_min,
    1 AS shipment_count
FROM
(
    SELECT
        s.tenant_id AS tenant_id,
        s.company_code AS company_code,
        s.facility_code AS facility_code,
        s.warehouse_code AS warehouse_code,
        s.plan_shipment AS plan_shipment,
        s.ship_date AS ship_date,
        any(s.customer_code) AS customer_code,
        any(s.header_route) AS route,
        any(s.header_carrier) AS carrier,
        any(s.header_shipment_status_code) AS status_code,
        count() AS lines,
        countIf((s.released_units > 0) AND (s.shipped_units >= s.released_units)) AS lines_shipped,
        countIf(s.is_scratched = 1) AS lines_scratched,
        countIf(s.released_units > s.shipped_units) AS lines_open,
        sum(s.released_units) AS released_units,
        sum(s.shipped_units) AS shipped_units,
        coalesce(
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(s.tenant_id, s.company_code, s.facility_code, s.warehouse_code, any(s.header_carrier), 'carrier_cutoff')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(s.tenant_id, '', s.facility_code, s.warehouse_code, any(s.header_carrier), 'carrier_cutoff')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(s.tenant_id, s.company_code, s.facility_code, '', any(s.header_carrier), 'carrier_cutoff')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(s.tenant_id, '', s.facility_code, '', any(s.header_carrier), 'carrier_cutoff')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(s.tenant_id, s.company_code, '', '', any(s.header_carrier), 'carrier_cutoff')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(s.tenant_id, '', '', '', any(s.header_carrier), 'carrier_cutoff')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(s.tenant_id, s.company_code, s.facility_code, s.warehouse_code, '', 'carrier_cutoff')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(s.tenant_id, '', s.facility_code, s.warehouse_code, '', 'carrier_cutoff')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(s.tenant_id, s.company_code, s.facility_code, '', '', 'carrier_cutoff')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(s.tenant_id, '', s.facility_code, '', '', 'carrier_cutoff')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(s.tenant_id, s.company_code, '', '', '', 'carrier_cutoff')),
        dictGetOrNull('ct_reporting.param_dict', 'value_num', tuple(s.tenant_id, '', '', '', '', 'carrier_cutoff'))) AS carrier_cutoff_min
    FROM ct_reporting.dv_planned_shipment_line AS s
    GROUP BY s.tenant_id, s.company_code, s.facility_code, s.warehouse_code, s.plan_shipment, s.ship_date
);
