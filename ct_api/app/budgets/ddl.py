"""ClickHouse objects behind budgets: the ct_plan.budget_values table and its policy.

The one place this DDL is written (plan B13). ct-api runs it on startup and before the
first push (sync.ensure); a server ct-api has not reached gets it from
GET /api/v1/budgets/ddl, ahead of reporting step 40, whose dv_budget reads the table.
The ct_plan database itself is created by clickhouse/access/ct_metric_builder.sql,
because the builder has no CREATE DATABASE.

ReplacingMergeTree on the natural key, versioned by ct_config.budgets.sync_version, so
the newest write of a key wins whatever order pushes arrive in (B8), and a delete is a
row with is_deleted = 1 (B6), as <t>_current does.
"""
from __future__ import annotations

import os

from app.metrics.ddl import build_tenant_policy_ddl

PLAN_DB = os.getenv("CT_PLAN_DB", "ct_plan")
TABLE = f"{PLAN_DB}.budget_values"

# Insert order; matches the table below.
COLUMNS = ("tenant_id", "company_code", "facility_code", "warehouse_code", "section_code",
           "activity_code", "period_type", "period_start", "budget_value", "budget_id",
           "sync_version", "is_deleted", "updated_at")

TABLE_DDL = f"""CREATE TABLE IF NOT EXISTS {TABLE}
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
COMMENT 'Budgets keyed in by the customer. Master copy is ct_config.budgets; written only by ct-api.'"""


def ensure_statements() -> list[str]:
    """The table, then the tenant row policy that limits direct readers of dv_budget to
    their own tenant (plan B5). Both idempotent."""
    return [TABLE_DDL, build_tenant_policy_ddl(TABLE)]
