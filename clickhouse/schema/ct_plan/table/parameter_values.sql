-- object: ct_plan.parameter_values
-- kind: table
-- source: ct_api/app/parameters/ddl.py

CREATE TABLE IF NOT EXISTS ct_plan.parameter_values
(
    `tenant_id` UInt16,
    `company_code` LowCardinality(String) DEFAULT '',
    `facility_code` LowCardinality(String),
    `warehouse_code` LowCardinality(String) DEFAULT '',
    `carrier_code` LowCardinality(String),
    `key` LowCardinality(String),
    `value` String,
    `value_num` Float64,
    `unit` LowCardinality(String),
    `effective_from` Date,
    `parameter_id` String,
    `sync_version` UInt64,
    `is_deleted` UInt8 DEFAULT 0,
    `updated_at` DateTime64(3, 'UTC')
)
ENGINE = ReplacingMergeTree(sync_version, is_deleted)
ORDER BY (tenant_id, key, company_code, facility_code, warehouse_code, carrier_code, effective_from)
COMMENT 'Operating parameters and capacities keyed in by the customer. Blank company_code = all companies of the tenant. Master copy is ct_config.parameters.';
