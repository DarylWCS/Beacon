"""The "Operations questions" example board: the spec's three questions, planned by hand.

The plans are written here rather than by the planner so the board appears without a
model call; their first refresh makes one analyst call each. They use what exists on
2026-10-18: metrics with thresholds where there are any (scratch_pct, arrived_on_time_pct)
and SQL over the ct_reporting views. Shift times, carrier cut-offs and putaway
tolerances are not in the data yet (spec Phase 2), so the answers say what was not
checked. Re-plan any card to let the planner do better once the data pack lands.
"""
from __future__ import annotations

TENANT = "tenant_id = {tenant:UInt16}"
WAREHOUSE = "({warehouse:String} = '' OR warehouse_code = {warehouse:String})"
FACILITY = "({facility:String} = '' OR facility_code = {facility:String})"

PICK_PROGRESS = f"""
SELECT facility_code, warehouse_code,
       sum(released_units) AS released,
       sum(shipped_units) AS shipped,
       released - shipped AS remaining,
       round(100 * shipped / nullIf(released, 0), 1) AS pct_shipped,
       sum(scratched_units) AS scratched,
       countIf(is_scratched = 1) AS scratched_lines
FROM ct_reporting.dv_planned_shipment_line
WHERE {TENANT} AND ship_date = {{date:Date}} AND {FACILITY} AND {WAREHOUSE}
GROUP BY facility_code, warehouse_code
ORDER BY facility_code, warehouse_code
""".strip()

PUTAWAY_BACKLOG = f"""
SELECT facility_code, warehouse_code,
       count() AS open_putaways,
       sum(pallet_qty) AS pallets_waiting,
       max(dateDiff('minute', created_ts, now('Africa/Johannesburg'))) AS oldest_wait_min
FROM ct_reporting.dv_task
WHERE {TENANT} AND task_type_code = 'P' AND is_open = 1 AND {FACILITY}
  AND ({{warehouse:String}} = '' OR warehouse_code = {{warehouse:String}})
GROUP BY facility_code, warehouse_code
ORDER BY facility_code, warehouse_code
""".strip()

LOADING = f"""
SELECT facility_code, warehouse_code,
       uniqExact(plan_shipment) AS shipments,
       uniqExactIf(plan_shipment, line_count > 0 AND shipped_units < released_units) AS shipments_open,
       sum(released_units) AS released,
       sum(shipped_units) AS shipped,
       round(100 * shipped / nullIf(released, 0), 1) AS pct_shipped
FROM ct_reporting.dv_planned_shipment_line
WHERE {TENANT} AND ship_date = {{date:Date}} AND {FACILITY} AND {WAREHOUSE}
GROUP BY facility_code, warehouse_code
ORDER BY facility_code, warehouse_code
""".strip()

QUESTION_CARDS = [
    {
        "title": "Picking across the DCs",
        "question": "What is the status of picking across all the DCs?",
        "plan": {"version": 1, "planned_at": "2026-10-18T00:00:00+00:00",
                 "notes": "Hand-written example. Picking progress is released vs shipped units "
                          "on the day's plan lines; there is no shift table, so remaining time "
                          "and required rate are not checked.",
                 "steps": [
                     {"id": "progress", "kind": "sql",
                      "purpose": "Released, shipped and remaining units on today's plan, per facility and warehouse.",
                      "sql": PICK_PROGRESS},
                     {"id": "picked_pct", "kind": "metric",
                      "purpose": "Picked shippers as a percentage of plan today, per warehouse.",
                      "metric_id": "picking_pct_compl", "window": "1d", "bucket": "1d",
                      "group_by": "warehouse"},
                     {"id": "scratches", "kind": "metric",
                      "purpose": "Scratched shippers as a percentage of plan today, against the 0.1% threshold.",
                      "metric_id": "scratch_pct", "window": "1d", "bucket": "1d",
                      "target": {"kind": "threshold"}, "good": "down"},
                 ]},
    },
    {
        "title": "Inbound, warehouse 02",
        "question": "Are there any problems in the inbound process of warehouse 02?",
        "plan": {"version": 1, "planned_at": "2026-10-18T00:00:00+00:00",
                 "notes": "Hand-written example, scoped to warehouse 02. Arrival on time uses the "
                          "95% threshold; there is no putaway tolerance yet, so the backlog is "
                          "reported but not judged.",
                 "steps": [
                     {"id": "arrivals", "kind": "metric",
                      "purpose": "Trucks that arrived within the tolerance of their booking today, against 95%.",
                      "metric_id": "arrived_on_time_pct", "window": "1d", "bucket": "1d",
                      "filters": {"warehouse_code": "02"}, "target": {"kind": "threshold"}},
                     {"id": "received", "kind": "metric",
                      "purpose": "Pallets received as a percentage of the pallets planned today.",
                      "metric_id": "received_pallets_pct_of_plan", "window": "1d", "bucket": "1d",
                      "filters": {"warehouse_code": "02"}},
                     {"id": "putaway", "kind": "sql",
                      "purpose": "Open putaway tasks, pallets waiting and the oldest wait, in warehouse 02.",
                      "sql": PUTAWAY_BACKLOG.replace(
                          "({warehouse:String} = '' OR warehouse_code = {warehouse:String})",
                          "warehouse_code = '02'")},
                 ]},
    },
    {
        "title": "Loading and late shipments",
        "question": "How is loading progressing, and are there any risks of orders being shipped late?",
        "plan": {"version": 1, "planned_at": "2026-10-18T00:00:00+00:00",
                 "notes": "Hand-written example. Progress is released vs shipped units per warehouse; "
                          "carriers are not filled in the data, and scheduled ship times and carrier cut-offs are not parsed yet, "
                          "so lateness is not checked.",
                 "steps": [
                     {"id": "loading", "kind": "sql",
                      "purpose": "Shipments due today, how many still have unshipped lines, and units shipped of released, per warehouse.",
                      "sql": LOADING},
                     {"id": "scratches", "kind": "metric",
                      "purpose": "Scratched shippers as a percentage of plan today, against the 0.1% threshold.",
                      "metric_id": "scratch_pct", "window": "1d", "bucket": "1d",
                      "target": {"kind": "threshold"}, "good": "down"},
                 ]},
    },
]
