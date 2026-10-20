-- object: ct_reporting.dv_customer
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

-- dv_customer — one row per customer (store) per site.
-- NOTE: SCWT_CUSTOMER carries no store name; delivery-point names live on the
-- trader table. The Clicks/Medical channel column is still unconfirmed
-- (spec §16) — add it here the moment its source is agreed.
CREATE OR REPLACE VIEW ct_reporting.dv_customer
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    tenant_id                    AS tenant_id,
    cpy_cd                       AS company_code,
    facl                         AS facility_code,
    whse                         AS warehouse_code,
    customer_code                AS customer_code,
    customer_status              AS customer_status_code,
    customer_type                AS customer_type_code,
    cust_profile                 AS customer_profile_code,
    container_type               AS container_type_code
FROM ct_master.v_scwt_customer;
