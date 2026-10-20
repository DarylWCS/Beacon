-- object: ct_reporting.param_dict
-- kind: dictionary
-- source: scripts/clickhouse/reporting/reporting_20_dictionaries.sql

-- Operating parameters (ct-config Parameters, ct_plan.parameter_values): the value in
-- force today per tenant, facility, carrier and key. The status views in step 40 look a
-- parameter up for the row's facility, then for every facility ('' ), so a facility
-- value overrides the tenant-wide one. Reads ct_plan directly: dv_parameter is step 40.
-- A missing key is NULL (dictGetOrNull), never 0. AI question card plan 2.1.
CREATE OR REPLACE DICTIONARY ct_reporting.param_dict
(
    tenant_id      UInt16,
    facility_code  String,
    carrier_code   String,
    key            String,
    value_num      Float64,
    value          String DEFAULT ''
)
PRIMARY KEY tenant_id, facility_code, carrier_code, key
SOURCE(CLICKHOUSE(QUERY 'SELECT tenant_id, facility_code, carrier_code, key, argMax(n, eff) AS value_num, argMax(v, eff) AS value FROM (SELECT tenant_id, facility_code, carrier_code, key, value AS v, value_num AS n, effective_from AS eff FROM ct_plan.parameter_values FINAL WHERE is_deleted = 0 AND effective_from <= today()) GROUP BY tenant_id, facility_code, carrier_code, key'))
LAYOUT(COMPLEX_KEY_HASHED())
LIFETIME(MIN 60 MAX 120);
