-- 2026-05-04: Composite entity keys
-- Adds key_fields (JSONB list of paths) and key_separator to entity_trackers.
-- Backfills key_fields from any existing key_field value.
-- Apply via: PGPASSWORD='...' psql -h localhost -p 5555 -U csnx -d ct_config -f docs/migrations/2026-05-04-entities-composite-keys.sql

BEGIN;

ALTER TABLE entity_trackers
  ADD COLUMN IF NOT EXISTS key_fields     JSONB        NOT NULL DEFAULT '[]'::jsonb,
  ADD COLUMN IF NOT EXISTS key_separator  VARCHAR(10)  NOT NULL DEFAULT ':';

-- Backfill: any existing tracker that has a non-empty key_field gets it wrapped into key_fields.
UPDATE entity_trackers
   SET key_fields = jsonb_build_array(key_field)
 WHERE key_field IS NOT NULL
   AND key_field <> ''
   AND key_fields = '[]'::jsonb;

COMMIT;
