-- object: ct_reporting.dv_warehouse
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

-- dv_warehouse — one row per company / facility / warehouse (the
-- scwt_whse_parms grain). warehouse_key is the one-column key Power BI
-- relationships need: every kv_ measure view that carries all three codes has
-- the same concat, so two measures from different sources slice by the same
-- warehouse. Added 2026-10-03 for the metric definitions (plan Task 14).
CREATE OR REPLACE VIEW ct_reporting.dv_warehouse
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    p.tenant_id                  AS tenant_id,
    p.cpy_cd                     AS company_code,
    p.facl                       AS facility_code,
    p.whse                       AS warehouse_code,
    concat(toString(p.cpy_cd), '|', toString(p.facl), '|',
           toString(p.whse))     AS warehouse_key
FROM ct_master.v_scwt_whse_parms AS p;
