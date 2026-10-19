-- object: ct_ai
-- kind: grant
-- source: clickhouse/access/ct_ai_user.sql

-- The allowlist. Nothing else is reachable: not `public`, not `system`, not `default`.
GRANT SELECT ON ct.* TO ct_ai;

GRANT SELECT ON ct_events.* TO ct_ai;

GRANT SELECT ON ct_master.* TO ct_ai;

-- Belt and braces: revoke anything a previous revision of this file may have granted.
REVOKE ALL ON system.* FROM ct_ai;

REVOKE ALL ON default.* FROM ct_ai;

-- Measure views. Beacon's assistant previews metrics through the same /values engine,
-- which reads ct_reporting.kv_<id>; ct_app_reader (reporting step 50) grants exactly that.
GRANT ct_app_reader TO ct_ai;
