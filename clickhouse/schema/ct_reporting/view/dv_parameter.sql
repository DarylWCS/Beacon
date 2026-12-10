-- object: ct_reporting.dv_parameter
-- kind: view

CREATE OR REPLACE VIEW ct_reporting.dv_parameter
DEFINER = default SQL SECURITY DEFINER
AS
SELECT
    tenant_id, company_code, facility_code, warehouse_code, carrier_code, key,
    argMax(v, eff) AS value,
    argMax(n, eff) AS value_num,
    any(u) AS unit,
    max(eff) AS effective_from
FROM
(
    SELECT tenant_id, company_code, facility_code, warehouse_code, carrier_code, key,
           value AS v, value_num AS n, unit AS u, effective_from AS eff
    FROM ct_plan.parameter_values FINAL
    WHERE (is_deleted = 0) AND (effective_from <= today())
)
GROUP BY tenant_id, company_code, facility_code, warehouse_code, carrier_code, key;
