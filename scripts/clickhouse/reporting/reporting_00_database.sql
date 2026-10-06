-- ============================================================================
-- Control Tower for Clicks -- reporting build, step 00
-- Create the ct_reporting database
--
-- ct_reporting is the only database a consumer is ever granted. Power BI, the
-- Control Tower UI and any analyst account read here and nowhere else.
--
-- Nothing in this folder creates or changes ct_master. Those tables are built
-- by ct_replica_writer from the feed definitions in ct_config. If a ct_master
-- table is missing or the wrong shape, the fix is
-- control-tower-poc/scripts/rebuild_replica_tables.py, never a file here.
--
-- Run order and what each file does: see README.md.
-- ============================================================================

CREATE DATABASE IF NOT EXISTS ct_reporting
COMMENT 'Control Tower exposed view layer -- consumers read here, never ct_master';


-- Databases created later, not needed for this build. Listed here as the map:
--   ct_admin     tenant registry and the tenant_of_user dictionary
--   ct_meta      catalogue of measures, views, columns, entitlements
--   ct_metering  usage roll-up from system.query_log
--   ct_rpt_<tenant> / ct_app_<tenant>   per-tenant exposure databases
