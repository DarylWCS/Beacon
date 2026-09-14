-- Old full-refresh tables superseded on 2026-09-14 by cdc replicas (<t>_current / <t>_raw,
-- views v_<t> / vh_<t>). Only these six of the 110 converted feeds had ever landed a table
-- in this ClickHouse. Review, then run:
--   docker compose exec -T clickhouse clickhouse-client --multiquery < clickhouse/drop_superseded_full_refresh_tables.sql
DROP TABLE IF EXISTS `ct`.`scwt_parcel_type`;    -- csnx-scwt_parcel_type   (0 rows)
DROP TABLE IF EXISTS `ct`.`scwt_plan_ship_cas`;  -- csnx-scwt_plan_ship_cas (13,966 rows)
DROP TABLE IF EXISTS `ct`.`scwt_plan_ship_drp`;  -- csnx-scwt_plan_ship_drp (0 rows)
DROP TABLE IF EXISTS `ct`.`scwt_plan_ship_exc`;  -- csnx-scwt_plan_ship_exc (219 rows)
DROP TABLE IF EXISTS `ct`.`scwt_plan_ship_hdr`;  -- csnx-scwt_plan_ship_hdr (902 rows)
DROP TABLE IF EXISTS `ct`.`scwt_plan_ship_lin`;  -- csnx-scwt_plan_ship_lin (168,657 rows)
-- Leftover from SCWT_ITEM's earlier target before it moved to ct_master:
DROP TABLE IF EXISTS `public`.`item_master_current`;
DROP TABLE IF EXISTS `public`.`item_master_raw`;
DROP VIEW  IF EXISTS `public`.`v_item_master`;
DROP VIEW  IF EXISTS `public`.`vh_item_master`;
