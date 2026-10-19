-- object: ct_reporting.dv_vendor
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

-- dv_vendor — one row per vendor per site.
-- NOTE: SCWT_VENDOR carries no vendor name; vendor_manfacturer is the closest
-- label and buyer_code the working attribute. Confirm the naming source.
CREATE OR REPLACE VIEW ct_reporting.dv_vendor
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    tenant_id                    AS tenant_id,
    cpy_cd                       AS company_code,
    facl                         AS facility_code,
    whse                         AS warehouse_code,
    vendor_code                  AS vendor_code,
    vendor_manfacturer           AS manufacturer,
    buyer_code                   AS buyer_code
FROM ct_master.v_vendor;
