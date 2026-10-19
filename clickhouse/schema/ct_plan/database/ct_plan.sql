-- object: ct_plan.ct_plan
-- kind: database
-- source: clickhouse/access/ct_metric_builder.sql

-- Budgets (ct_api/app/budgets/). ct-api keeps ct_plan.budget_values in step with
-- ct_config.budgets as this user: it creates the table on startup, writes every saved
-- row, and reads the copy back to reconcile it. ct_reporting.dv_budget reads the table
-- as the step 40 definer, not as this user, and no consumer is granted ct_plan.
-- The row-policy rights for the table's tenant_scope policy are granted by reporting
-- step 70 `admin`, with the ct_metric ones.
CREATE DATABASE IF NOT EXISTS ct_plan
COMMENT 'Budgets keyed in by the customer. Master copy is ct_config.budgets; read only through ct_reporting.dv_budget.';
