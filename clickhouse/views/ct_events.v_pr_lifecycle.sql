-- DESIGN OF RECORD (2026-10-19): the objects in this file are also in clickhouse/schema/,
-- one file per object, which the schema manager (ct-config -> Schema) checks every server
-- against. Change both until the numbered steps become wrappers (schema manager plan, Phase 4).

-- Planned-receipt lifecycle: a composite entity stitched from three event types.
-- Keyed by (company, warehouse, PR). Field names are the event types' fields as
-- ct-writer slugs them (PR Booked: cpy_cd/warehouse/pr; PR Arrived and Pallet
-- Received: cpy_cd/whse/pr). The PR number is typed "number" (Float64) on two of
-- the event types and "string" on the third, so every side is normalised to the
-- string form of the integer before joining. Timestamps are the business-event
-- timestamps.
CREATE OR REPLACE VIEW ct_events.v_pr_lifecycle AS
WITH booked AS (
    SELECT cpy_cd, warehouse, toString(toInt64(pr)) AS pr,
           min(timestamp)          AS booked_at,
           anyLast(schd_date_time) AS scheduled_for
    FROM ct_events.pr_booked_raw FINAL
    WHERE pr IS NOT NULL
    GROUP BY cpy_cd, warehouse, pr
),
arrived AS (
    SELECT cpy_cd, whse AS warehouse, toString(toInt64(pr)) AS pr,
           min(timestamp) AS arrived_at
    FROM ct_events.pr_arrived_raw FINAL
    WHERE pr IS NOT NULL
    GROUP BY cpy_cd, whse, pr
),
received AS (
    SELECT cpy_cd, whse AS warehouse, toString(toInt64OrNull(pr)) AS pr,
           min(timestamp)       AS first_pallet_at,
           max(timestamp)       AS last_pallet_at,
           uniqExact(pallet_id) AS pallets_received
    FROM ct_events.pallet_received_raw FINAL
    WHERE toInt64OrNull(pr) IS NOT NULL
    GROUP BY cpy_cd, whse, pr
)
SELECT
    b.cpy_cd, b.warehouse, b.pr,
    b.booked_at, b.scheduled_for,
    a.arrived_at,
    r.first_pallet_at, r.last_pallet_at, r.pallets_received,
    dateDiff('minute', b.booked_at, a.arrived_at)      AS booked_to_arrived_min,
    dateDiff('minute', a.arrived_at, r.last_pallet_at) AS dock_to_last_pallet_min
FROM booked b
LEFT JOIN arrived  a ON a.cpy_cd = b.cpy_cd AND a.warehouse = b.warehouse AND a.pr = b.pr
LEFT JOIN received r ON r.cpy_cd = b.cpy_cd AND r.warehouse = b.warehouse AND r.pr = b.pr;
