"""The "Operations questions" example board: the spec's three questions, planned by hand.

The plans are written here rather than by the planner so the board appears without a
model call; their first refresh makes one analyst call each. They read the status
views (reporting step 40: dv_receipt_due, dv_shipment_due, dv_putaway_backlog,
dv_open_assignment) and the metrics with thresholds (scratch_pct, arrived_on_time_pct).

A breach column is NULL, not 0, while the parameter it is judged by is not set: the
status check (app/ai/insight/verify.py) reads a 0 as "checked and fine", and an unset
level must read as "not judged". The same queries are the worked examples the planner
finds (EXAMPLES, seeded at startup).
"""
from __future__ import annotations

TENANT = "tenant_id = {tenant:UInt16}"
FACILITY = "({facility:String} = '' OR facility_code = {facility:String})"
WAREHOUSE = "({warehouse:String} = '' OR warehouse_code = {warehouse:String})"

PICK_PROGRESS = f"""
SELECT facility_code, warehouse_code,
       count() AS shipments,
       sum(is_closed) AS shipments_closed,
       sum(lines_open) AS lines_open,
       sum(released_units) AS released,
       sum(shipped_units) AS shipped,
       released - shipped AS remaining,
       round(100 * shipped / nullIf(released, 0), 1) AS pct_shipped
FROM ct_reporting.dv_shipment_due
WHERE {TENANT} AND ship_date = {{date:Date}} AND {FACILITY} AND {WAREHOUSE}
GROUP BY facility_code, warehouse_code
ORDER BY facility_code, warehouse_code
""".strip()

OPEN_PICKS = f"""
SELECT facility_code, warehouse_code,
       count() AS open_assignments,
       sum(is_started) AS started,
       count() - sum(is_started) AS not_started,
       sum(case_qty) AS cases_open
FROM ct_reporting.dv_open_assignment
WHERE {TENANT} AND work_type = 'SLT' AND ship_date = {{date:Date}} AND {FACILITY} AND {WAREHOUSE}
GROUP BY facility_code, warehouse_code
ORDER BY facility_code, warehouse_code
""".strip()

RECEIPTS = f"""
SELECT facility_code, warehouse_code,
       count() AS receipts_due,
       sum(is_arrived) AS arrived,
       sum(is_late_arrival) AS late_arrivals,
       countIf(is_arrived = 0 AND scheduled_ts IS NOT NULL
               AND scheduled_ts + toIntervalMinute(ifNull(arrival_tolerance_min, 0)) < {{now:DateTime}})
           AS not_arrived_overdue,
       sum(is_complete) AS completed,
       multiIf(countIf(variance_rag = 'red') > 0, 'red', countIf(variance_rag = 'amber') > 0, 'amber',
               countIf(variance_rag = 'green') > 0, 'green', '') AS worst_variance_rag,
       countIf(variance_rag IN ('red', 'amber')) AS receipts_off_expected,
       any(arrival_tolerance_min) AS tolerance_level_min
FROM ct_reporting.dv_receipt_due
WHERE {TENANT} AND scheduled_date = {{date:Date}} AND {FACILITY} AND {WAREHOUSE}
GROUP BY facility_code, warehouse_code
ORDER BY facility_code, warehouse_code
""".strip()

PUTAWAY = f"""
SELECT facility_code, warehouse_code,
       count() AS open_putaways,
       sum(pallet_qty) AS pallets_waiting,
       max(dateDiff('minute', created_ts, {{now:DateTime}})) AS oldest_wait_min,
       if(any(age_red_min) IS NULL, NULL,
          countIf(dateDiff('minute', created_ts, {{now:DateTime}}) >= age_red_min)) AS wait_breach,
       if(any(backlog_red_pallets) IS NULL, NULL,
          toUInt8(sum(pallet_qty) >= any(backlog_red_pallets))) AS backlog_breach,
       any(age_red_min) AS wait_red_level_min,
       any(backlog_red_pallets) AS backlog_red_level
FROM ct_reporting.dv_putaway_backlog
WHERE {TENANT} AND {FACILITY} AND {WAREHOUSE}
GROUP BY facility_code, warehouse_code
ORDER BY facility_code, warehouse_code
""".strip()

LOADING = f"""
SELECT facility_code, warehouse_code,
       count() AS shipments_due,
       sum(is_closed) AS shipments_closed,
       count() - sum(is_closed) AS shipments_open,
       sum(lines_open) AS lines_open,
       round(100 * sum(shipped_units) / nullIf(sum(released_units), 0), 1) AS pct_shipped,
       any(carrier_cutoff_min) AS carrier_cutoff_min
FROM ct_reporting.dv_shipment_due
WHERE {TENANT} AND ship_date = {{date:Date}} AND {FACILITY} AND {WAREHOUSE}
GROUP BY facility_code, warehouse_code
ORDER BY facility_code, warehouse_code
""".strip()

SCRATCHES = {"id": "scratches", "kind": "metric",
             "purpose": "Scratched shippers as a percentage of plan today, against the 0.1% threshold.",
             "metric_id": "scratch_pct", "window": "1d", "bucket": "1d",
             "target": {"kind": "threshold"}, "good": "down"}

PLANNED_AT = "2026-10-18T00:00:00+00:00"

QUESTION_CARDS = [
    {
        "title": "Picking across the DCs",
        "question": "What is the status of picking across all the DCs?",
        "plan": {"version": 2, "planned_at": PLANNED_AT,
                 "notes": "Hand-written example on the status views. There is no shift end or "
                          "carrier cut-off yet (Parameters), so time left and the rate needed "
                          "are not checked.",
                 "steps": [
                     {"id": "progress", "kind": "sql",
                      "purpose": "Shipments, open lines and units shipped of released for today's plan, per facility and warehouse.",
                      "sql": PICK_PROGRESS},
                     {"id": "open_picks", "kind": "sql",
                      "purpose": "Selection-pick assignments for today not yet complete, started or not.",
                      "sql": OPEN_PICKS},
                     SCRATCHES,
                 ]},
    },
    {
        "title": "Inbound, warehouse 02",
        "question": "Are there any problems in the inbound process of warehouse 02?",
        "plan": {"version": 2, "planned_at": PLANNED_AT,
                 "notes": "Hand-written example, scoped to warehouse 02. Receipt variance and "
                          "putaway levels are judged only once they are set in Parameters.",
                 "steps": [
                     {"id": "arrivals", "kind": "metric",
                      "purpose": "Trucks that arrived within the tolerance of their booking today, against 95%.",
                      "metric_id": "arrived_on_time_pct", "window": "1d", "bucket": "1d",
                      "filters": {"warehouse_code": "02"}, "target": {"kind": "threshold"}},
                     {"id": "receipts", "kind": "sql",
                      "purpose": "Receipts due today in warehouse 02: arrived, late, overdue and not arrived, completed, off expected.",
                      "sql": RECEIPTS.replace(WAREHOUSE, "warehouse_code = '02'")},
                     {"id": "putaway", "kind": "sql",
                      "purpose": "Open putaway tasks, pallets waiting and the oldest wait in warehouse 02, against the putaway levels.",
                      "sql": PUTAWAY.replace(WAREHOUSE, "warehouse_code = '02'")},
                 ]},
    },
    {
        "title": "Loading and late shipments",
        "question": "How is loading progressing, and are there any risks of orders being shipped late?",
        "plan": {"version": 2, "planned_at": PLANNED_AT,
                 "notes": "Hand-written example. CSnx has no scheduled ship time and no shipment-complete "
                          "status here, so lateness cannot be judged: a line open after its ship "
                          "date is a short-ship. Risk before the cut-off needs carrier_cutoff or "
                          "shift_end in Parameters.",
                 "steps": [
                     {"id": "loading", "kind": "sql",
                      "purpose": "Shipments due today, closed and still open, open lines and units shipped, per warehouse.",
                      "sql": LOADING},
                     SCRATCHES,
                 ]},
    },
]

# Worked examples for the planner (find_examples), seeded verified at startup.
EXAMPLES = [
    {"question": "What is the status of picking across all the DCs?", "sql": PICK_PROGRESS,
     "card_type": "insight", "notes": "With OPEN_PICKS (dv_open_assignment, work_type 'SLT') and scratch_pct.",
     "tags": ["picking", "ai-question"]},
    {"question": "Are there any problems in the inbound process of warehouse 02?",
     "sql": RECEIPTS.replace(WAREHOUSE, "warehouse_code = '02'"),
     "card_type": "insight", "notes": "With dv_putaway_backlog and arrived_on_time_pct (warehouse_code 02).",
     "tags": ["receiving", "putaway", "ai-question"]},
    {"question": "How is loading progressing, and are there any risks of orders being shipped late?",
     "sql": LOADING, "card_type": "insight",
     "notes": "Today's shipments on dv_shipment_due. Lateness is not in the data (no ship time or "
              "shipment-complete status); a line open after its ship date is a short-ship.",
     "tags": ["shipping", "ai-question"]},
]


async def seed_examples(db) -> int:
    """Insert the worked examples that are missing (by question). Insert-only: an example
    someone has edited or unverified is left as it is."""
    from sqlalchemy import select
    from app.models.ai_catalog import AiQueryExample

    have = set((await db.execute(select(AiQueryExample.question))).scalars().all())
    added = 0
    for e in EXAMPLES:
        if e["question"] in have:
            continue
        search = " ".join([e["question"], e.get("notes") or "", " ".join(e["tags"]), e["sql"]]).lower()
        db.add(AiQueryExample(question=e["question"], sql=e["sql"], card_type=e["card_type"],
                              notes=e["notes"], verified=True, verified_by="seed (plan 2.4)",
                              last_run_ok=True, tags=e["tags"], search_text=search))
        added += 1
    if added:
        await db.commit()
    return added
