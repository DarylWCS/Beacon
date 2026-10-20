-- object: ct_events.ct_events
-- kind: database
-- source: ct_writer

CREATE DATABASE IF NOT EXISTS ct_events
COMMENT 'Business events from cdc-service, kept apart from the replica tables in ct_master';
