-- DESIGN OF RECORD (2026-10-19): the objects in this file are also in clickhouse/schema/,
-- one file per object, which the schema manager (ct-config -> Schema) checks every server
-- against. Change both until the numbered steps become wrappers (schema manager plan, Phase 4).

-- Task lifecycle timings straight from the CDC replica of CSNX.SCWT_TASK.
-- The source table carries its own milestones (READY_*, START_*, COMPLETE_* date + time
-- columns, TIME mapped to String by the feed), so no event stitching is needed.
-- Dates outside ClickHouse's Date range were clamped on load (1970-01-01 / 2149-06-06);
-- the WHERE excludes tasks whose completion date is a clamped sentinel or unset.
CREATE OR REPLACE VIEW ct_master.v_task_cycle_times AS
SELECT
    cpy_cd,
    task_facl,
    task_whse,
    task_id,
    task_type,
    task_status,
    employee_code,
    assignment,
    parseDateTimeBestEffortOrNull(concat(toString(ready_date), ' ', ready_time))       AS ready_at,
    parseDateTimeBestEffortOrNull(concat(toString(start_date), ' ', start_time))       AS started_at,
    parseDateTimeBestEffortOrNull(concat(toString(complete_date), ' ', complete_time)) AS completed_at,
    dateDiff('second', ready_at, started_at)     AS wait_seconds,
    dateDiff('second', started_at, completed_at) AS work_seconds,
    dateDiff('second', ready_at, completed_at)   AS cycle_seconds
FROM ct_master.v_scwt_task
WHERE complete_date > toDate('1970-01-01') AND complete_date < toDate('2149-06-06')
  AND ready_date    > toDate('1970-01-01');
