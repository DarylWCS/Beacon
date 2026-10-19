-- object: ct_plan.budget_values
-- kind: table
-- source: ct_api/app/budgets/ddl.py

CREATE TABLE IF NOT EXISTS ct_plan.budget_values
(
    tenant_id       UInt16,
    company_code    LowCardinality(String),
    facility_code   LowCardinality(String),
    warehouse_code  LowCardinality(String),
    section_code    LowCardinality(String),
    activity_code   LowCardinality(String),
    period_type     LowCardinality(String),
    period_start    Date,
    budget_value    Decimal(18, 4),
    budget_id       String,
    sync_version    UInt64,
    is_deleted      UInt8 DEFAULT 0,
    updated_at      DateTime64(3, 'UTC')
)
ENGINE = ReplacingMergeTree(sync_version, is_deleted)
ORDER BY (tenant_id, company_code, facility_code, warehouse_code, section_code,
          activity_code, period_type, period_start)
COMMENT 'Budgets keyed in by the customer. Master copy is ct_config.budgets; written only by ct-api.';
