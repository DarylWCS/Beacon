-- 2026-05-04: Entities feature
-- Adds the `columns` array config to entity_trackers and creates the entities runtime table.
-- Apply via psql through the Cloud SQL Auth Proxy on localhost:5555:
--   PGPASSWORD='<password>' psql -h localhost -p 5555 -U csnx -d ct_config -f docs/migrations/2026-05-04-entities.sql
--   PGPASSWORD='<password>' psql -h localhost -p 5555 -U csnx -d ct_data   -f docs/migrations/2026-05-04-entities.sql

BEGIN;

-- Run against ct_config (configuration DB)
ALTER TABLE entity_trackers
  ADD COLUMN IF NOT EXISTS columns JSONB NOT NULL DEFAULT '[]'::jsonb;

COMMIT;

-- The entities runtime table is also created automatically by the Config API on startup
-- via Base.metadata.create_all(). Run this section manually only against ct_data if you
-- want to bootstrap the table without starting the API.
--
-- BEGIN;
-- CREATE TABLE IF NOT EXISTS entities (
--   tracker_id  VARCHAR(50) NOT NULL REFERENCES entity_trackers(id) ON DELETE CASCADE,
--   entity_key  VARCHAR(200) NOT NULL,
--   data        JSONB NOT NULL DEFAULT '{}'::jsonb,
--   created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
--   updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
--   PRIMARY KEY (tracker_id, entity_key)
-- );
-- CREATE INDEX IF NOT EXISTS entities_updated_at_idx ON entities (updated_at);
-- COMMIT;
