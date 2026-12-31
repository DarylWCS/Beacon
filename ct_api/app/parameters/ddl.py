"""ClickHouse ct_plan.parameter_values and its tenant policy (as app/budgets/ddl.py).

ReplacingMergeTree on the natural key, versioned by ct_config.parameters.sync_version,
a delete a row with is_deleted = 1. value_num is the value as a number (minutes after
midnight for a time) so a view can compare with it directly. ct_reporting.dv_parameter
(step 40) reads it.

company_code and warehouse_code ('' = every company / warehouse) are not in COLUMNS:
ct_config.parameters has no such fields, so rows pushed from here take the default.
"""
from __future__ import annotations

from app.budgets.ddl import PLAN_DB
from app.metrics.ddl import build_tenant_policy_ddl

TABLE = f"{PLAN_DB}.parameter_values"

COLUMNS = ("tenant_id", "facility_code", "carrier_code", "key", "value", "value_num", "unit",
           "effective_from", "parameter_id", "sync_version", "is_deleted", "updated_at")

TABLE_DDL = f"""CREATE TABLE IF NOT EXISTS {TABLE}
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
COMMENT 'Operating parameters and capacities keyed in by the customer. Blank company_code = all companies of the tenant. Master copy is ct_config.parameters.'"""


def ensure_statements() -> list[str]:
    return [TABLE_DDL, build_tenant_policy_ddl(TABLE)]
