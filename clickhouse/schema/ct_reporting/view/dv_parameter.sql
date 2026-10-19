-- object: ct_reporting.dv_parameter
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

-- dv_parameter -- operating parameters in force today, one row per tenant, facility,
-- carrier and key ('' = every facility / carrier). Keyed in ct-config Parameters;
-- ct_plan.parameter_values is ct-api's copy. Views read them through param_dict (step 20).
CREATE OR REPLACE VIEW ct_reporting.dv_parameter
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    tenant_id,
    facility_code,
    carrier_code,
    key,
    argMax(v, eff)                     AS value,
    argMax(n, eff)                     AS value_num,
    any(u)                             AS unit,
    max(eff)                           AS effective_from
FROM (
    SELECT tenant_id, facility_code, carrier_code, key, value AS v, value_num AS n,
           unit AS u, effective_from AS eff
    FROM ct_plan.parameter_values FINAL
    WHERE is_deleted = 0 AND effective_from <= today()
)
GROUP BY tenant_id, facility_code, carrier_code, key;
