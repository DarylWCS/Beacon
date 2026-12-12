-- object: ct_reporting.param_dict
-- kind: dictionary

CREATE OR REPLACE DICTIONARY ct_reporting.param_dict
(
    `tenant_id` UInt16,
    `company_code` String,
    `facility_code` String,
    `warehouse_code` String,
    `carrier_code` String,
    `key` String,
    `value_num` Float64,
    `value` String DEFAULT ''
)
PRIMARY KEY tenant_id, company_code, facility_code, warehouse_code, carrier_code, key
SOURCE(CLICKHOUSE(QUERY 'SELECT tenant_id, company_code, facility_code, warehouse_code, carrier_code, key, argMax(n, eff) AS value_num, argMax(v, eff) AS value FROM (SELECT tenant_id, company_code, facility_code, warehouse_code, carrier_code, key, value AS v, value_num AS n, effective_from AS eff FROM ct_plan.parameter_values FINAL WHERE is_deleted = 0 AND effective_from <= today()) GROUP BY tenant_id, company_code, facility_code, warehouse_code, carrier_code, key'))
LIFETIME(MIN 60 MAX 120)
LAYOUT(COMPLEX_KEY_HASHED());
