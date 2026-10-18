"""Measures and metrics over the status views (AI question card plan 2.3).

Idempotent: a measure or metric that exists is left alone. Run against the Config API:

    python scripts/create_question_measures.py            # plan
    python scripts/create_question_measures.py --apply

The views are ct_reporting.dv_receipt_due, dv_shipment_due and dv_open_assignment
(reporting step 40). No thresholds are set here: amber / red levels are the customer's
to choose, in ct-config (Metrics); the views' own flags come from Parameters -- except
picks_released (KPI value card plan 0.2), whose red < 80 / amber < 95 were decided on
2026-10-18 and are read as a percentage of plan on a progress card.
"""
import argparse
import os
import sys

import requests

CT_API = os.getenv("CT_API_URL", "http://localhost:8001/api/v1")
BY = [{"field": "facility_code", "as": "facility"}, {"field": "warehouse_code", "as": "warehouse"},
      {"field": "company_code", "as": "company_code"}]

MEASURES = [
    dict(id="receipts_due", display_name="Receipts due", type="SUM", source_view="dv_receipt_due",
         value_column="receipt_count", time_column="scheduled_date", detail_level="1d",
         definition="Receipts (PRs) scheduled for the day."),
    dict(id="receipts_arrived", display_name="Receipts arrived", type="SUM", source_view="dv_receipt_due",
         value_column="is_arrived", time_column="scheduled_date", detail_level="1d",
         definition="Receipts scheduled for the day whose truck has arrived."),
    dict(id="receipts_late_arrival", display_name="Receipts arrived late", type="SUM",
         source_view="dv_receipt_due", value_column="is_late_arrival", time_column="scheduled_date",
         detail_level="1d",
         definition="Receipts whose truck arrived later than the arrival tolerance after the schedule."),
    dict(id="shipments_due", display_name="Shipments due", type="SUM", source_view="dv_shipment_due",
         value_column="shipment_count", time_column="ship_date", detail_level="1d",
         definition="Planned shipments with that ship date."),
    dict(id="shipments_closed", display_name="Shipments closed", type="SUM", source_view="dv_shipment_due",
         value_column="is_closed", time_column="ship_date", detail_level="1d",
         definition="Planned shipments whose released units have all shipped."),
    dict(id="shipment_lines_open", display_name="Shipment lines open", type="SUM",
         source_view="dv_shipment_due", value_column="lines_open", time_column="ship_date",
         detail_level="1d", definition="Plan lines with units released and not yet shipped."),
    dict(id="released_shippers", display_name="Released shippers", type="SUM",
         source_view="dv_planned_shipment_line", value_column="released_shippers",
         time_column="ship_date", detail_level="1d",
         filter="header_shipment_status_code != '4'",
         group_by=BY + [{"field": "section_code", "as": "section"}, {"field": "order_type", "as": "ordertype"}],
         definition="Shippers released to pick on the day's plan lines, by ship date: the "
                    "like-for-like actual for plan_pick_shippers (KPI value card plan K2)."),
    dict(id="open_picks", display_name="Open pick assignments", type="SUM",
         source_view="dv_open_assignment", value_column="assignment_count", time_column="assign_date",
         detail_level="1d", filter="work_type = 'SLT'",
         definition="Selection-pick (SLT) assignments not yet complete, by the day they were assigned."),
]

METRICS = [
    dict(id="receipts_late_pct", display_name="Receipts arrived late %", unit="%",
         formula="IF(receipts_arrived > 0, receipts_late_arrival / receipts_arrived * 100, 0)",
         description="Of the receipts that arrived, the share later than the arrival tolerance."),
    dict(id="shipments_closed_pct", display_name="Shipments closed %", unit="%",
         formula="IF(shipments_due > 0, shipments_closed / shipments_due * 100, 0)",
         description="Planned shipments for the day whose released units have all shipped."),
    dict(id="receipts_due_m", display_name="Receipts due", unit="receipts", formula="receipts_due",
         description="Receipts scheduled for the day."),
    dict(id="shipment_lines_open_m", display_name="Shipment lines open", unit="lines",
         formula="shipment_lines_open", description="Plan lines released and not yet shipped."),
    dict(id="picks_released", display_name="Picks released", unit="shippers",
         formula="released_shippers",
         description="Shippers released to pick for the ship date. Compared with Planned picks "
                     "(plan_pick_shippers_m) on a progress card; its thresholds are percent of plan.",
         thresholds={"red": "< 80", "amber": "< 95", "green": ">= 95"}),
    dict(id="open_picks_m", display_name="Open pick assignments", unit="assignments",
         formula="open_picks", description="Selection-pick assignments not yet complete."),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    have_m = {m["id"] for m in requests.get(f"{CT_API}/accumulators", timeout=30).json()}
    have_k = {m["id"] for m in requests.get(f"{CT_API}/metrics", timeout=30).json()}
    for m in MEASURES:
        if m["id"] in have_m:
            print(f"  measure {m['id']}: exists")
            continue
        body = {"source_kind": "view", "group_by": m.pop("group_by", BY), "filter": m.pop("filter", ""), **m}
        print(f"  measure {m['id']}: create")
        if a.apply:
            r = requests.post(f"{CT_API}/accumulators", json=body, timeout=300)
            if r.status_code >= 300:
                print(f"    FAILED {r.status_code}: {r.text[:400]}")
                return 1
            print(f"    {r.json().get('build_status')}")
    for k in METRICS:
        if k["id"] in have_k:
            print(f"  metric {k['id']}: exists")
            continue
        print(f"  metric {k['id']}: create")
        if a.apply:
            r = requests.post(f"{CT_API}/metrics", json=k, timeout=300)
            if r.status_code >= 300:
                print(f"    FAILED {r.status_code}: {r.text[:400]}")
                return 1
            print(f"    breakdowns {r.json().get('breakdowns')}")
    print("done" if a.apply else "nothing changed; add --apply")
    return 0


if __name__ == "__main__":
    sys.exit(main())
