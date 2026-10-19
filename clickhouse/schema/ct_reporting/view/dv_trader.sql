-- object: ct_reporting.dv_trader
-- kind: view
-- min_ch_version: 24.4
-- source: scripts/clickhouse/reporting/reporting_40_curated_views.sql

-- dv_trader — one row per trader per site: the named delivery points.
CREATE OR REPLACE VIEW ct_reporting.dv_trader
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    tenant_id                    AS tenant_id,
    cpy_cd                       AS company_code,
    facl                         AS facility_code,
    whse                         AS warehouse_code,
    trader_code                  AS trader_code,
    trader_type                  AS trader_type_code,
    trader_name                  AS trader_name,
    city                         AS city,
    state_region                 AS state_region,
    brand                        AS brand
FROM ct_master.v_trader;
