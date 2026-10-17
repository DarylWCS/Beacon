"""System reports that ship with Beacon, over the ct_reporting views.

Inserted only when missing, so an admin's edits in ct-config are never overwritten.
Columns are left empty and learned from ClickHouse on the first run (service.run).
"""
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.report import Report

_WAREHOUSE = {"name": "warehouse", "label": "Warehouse", "type": "select", "column": "warehouse"}
_SECTION = {"name": "section", "label": "Section", "type": "select", "column": "section"}

SYSTEM_REPORTS = [
    {
        # The sparkline pilot (docs/superpowers/plans/2026-10-16-report-sparkline-columns.md).
        # dv_item is per warehouse, so the key is warehouse + owner + item, built the same
        # way in both queries. Shipped, not ordered, quantity; the window ends this week.
        "id": "item_sales_trend",
        "name": "Item sales trend",
        "category": "Inventory",
        "description": "Items with their shipped units for each of the last 12 weeks, this week so far.",
        "sql": """SELECT concat(warehouse_code, '|', item_owner, '|', item_code) AS item_key,
       warehouse_code AS warehouse, item_owner AS owner, item_code AS item,
       item_description AS description, item_status_code AS status
FROM ct_reporting.dv_item""",
        "params": [_WAREHOUSE,
                   {"name": "item", "label": "Item", "type": "text", "column": "item"},
                   {"name": "description", "label": "Description", "type": "text",
                    "column": "description"}],
        "columns": [{
            "k": "shipped_12w", "label": "Shipped, last 12 weeks", "format": "spark", "align": "left",
            "series": {
                "key": "item_key", "bucket": "week", "points": 12,
                "sql": """SELECT concat(warehouse_code, '|', item_owner, '|', item_code) AS key,
       toStartOfWeek(header_ship_date, 1) AS bucket, sum(shipped_qty) AS value
FROM ct_reporting.dv_shipment_line
WHERE concat(warehouse_code, '|', item_owner, '|', item_code) IN {keys:Array(String)}
  AND header_ship_date >= {from:Date} AND header_ship_date < {to:Date}
GROUP BY key, bucket""",
            },
        }],
        "default_sort": {"column": "item", "dir": "asc"},
        "row_limit": 100,
    },
    {
        # Not "open assignments": dv_assignment.is_complete is set for every row that has
        # an end time (all of them), and what status A / C / U mean is not confirmed yet,
        # so status is a criterion the viewer picks rather than a filter baked in here.
        "id": "assignments_by_ship_date",
        "name": "Assignments by ship date",
        "category": "Operations",
        "description": "Pick assignments for a ship date range, filterable by status, earliest first.",
        "sql": """SELECT warehouse_code AS warehouse, section_code AS section, assignment_id,
       work_type, status_code AS status, employee_name AS employee,
       customer_code AS customer, route, ship_date, case_qty AS cases, line_qty AS lines,
       standard_minutes, started_ts AS started, completed_ts AS completed
FROM ct_reporting.dv_assignment""",
        "params": [{"name": "ship_date", "label": "Ship date", "type": "date_range",
                    "column": "ship_date", "required": True, "default": "last_7_days"},
                   _WAREHOUSE, _SECTION,
                   {"name": "status", "label": "Status", "type": "select", "column": "status"},
                   {"name": "work_type", "label": "Work type", "type": "select", "column": "work_type"},
                   {"name": "employee", "label": "Employee", "type": "text", "column": "employee"}],
        "default_sort": {"column": "ship_date", "dir": "asc"},
    },
    {
        "id": "completed_assignments",
        "name": "Completed assignments",
        "category": "Operations",
        "description": "Pick assignments completed in a period, with performance against standard.",
        "sql": """SELECT warehouse_code AS warehouse, section_code AS section, assignment_id,
       work_type, employee_name AS employee, customer_code AS customer,
       completed_ts AS completed, case_qty AS cases, line_qty AS lines,
       actual_minutes, standard_minutes,
       round(if(actual_minutes > 0, standard_minutes / actual_minutes * 100, NULL), 1) AS performance_pct
FROM ct_reporting.dv_assignment
WHERE is_complete = 1""",
        "params": [{"name": "period", "label": "Completed", "type": "date_range",
                    "column": "completed", "required": True, "default": "last_7_days"},
                   _WAREHOUSE, _SECTION,
                   {"name": "work_type", "label": "Work type", "type": "select", "column": "work_type"},
                   {"name": "employee", "label": "Employee", "type": "text", "column": "employee"}],
        "default_sort": {"column": "completed", "dir": "desc"},
    },
    {
        "id": "cycle_count_variances",
        "name": "Cycle count variances",
        "category": "Inventory",
        "description": "Completed counts where the counted quantity differed from the system.",
        "sql": """SELECT warehouse_code AS warehouse, section_code AS section,
       location_code AS location, item_code AS item, before_qty AS system_qty,
       entered_qty AS counted_qty, variance_qty, employee_name AS counted_by,
       completed_ts AS counted
FROM ct_reporting.dv_cycle_count
WHERE variance_qty != 0 AND completed_ts IS NOT NULL""",
        "params": [{"name": "period", "label": "Counted", "type": "date_range",
                    "column": "counted", "required": True, "default": "last_7_days"},
                   _WAREHOUSE, _SECTION,
                   {"name": "item", "label": "Item", "type": "text", "column": "item"}],
        "default_sort": {"column": "counted", "dir": "desc"},
    },
    {
        "id": "scratched_shipment_lines",
        "name": "Scratched shipment lines",
        "category": "Outbound",
        "description": "Planned shipment lines released but not fully shipped, largest shortfall first.",
        "sql": """SELECT warehouse_code AS warehouse, ship_date, customer_code AS customer,
       order_number, item_code AS item, item_description, pack_code AS pack,
       released_qty, shipped_qty, scratched_qty, scratched_units
FROM ct_reporting.dv_planned_shipment_line
WHERE is_scratched = 1""",
        "params": [{"name": "ship_date", "label": "Ship date", "type": "date_range",
                    "column": "ship_date", "required": True, "default": "last_7_days"},
                   _WAREHOUSE,
                   {"name": "customer", "label": "Customer", "type": "select", "column": "customer"},
                   {"name": "item", "label": "Item", "type": "text", "column": "item"}],
        "default_sort": {"column": "scratched_units", "dir": "desc"},
    },
    {
        "id": "shippers_picked_by_employee",
        "name": "Shippers picked by employee",
        "category": "Productivity",
        "description": "Completed shipper (SLT) picking per employee in a period, with shippers per hour.",
        # The period filters before the GROUP BY, so it is a placeholder, not a column filter.
        "sql": """SELECT warehouse_code AS warehouse, employee_code, any(employee_name) AS employee,
       count() AS assignments, sum(case_qty) AS shippers,
       sum(actual_minutes) AS minutes_worked,
       round(sum(case_qty) / nullIf(sum(actual_minutes) / 60, 0), 1) AS shippers_per_hour
FROM ct_reporting.dv_assignment
WHERE work_type = 'SLT' AND is_complete = 1
  AND completed_ts >= {period_from:DateTime} AND completed_ts < {period_to:DateTime}
GROUP BY warehouse_code, employee_code""",
        "params": [{"name": "period", "label": "Completed", "type": "date_range",
                    "required": True, "default": "last_7_days"},
                   _WAREHOUSE],
        "default_sort": {"column": "shippers", "dir": "desc"},
    },
]


async def seed_reports(db: AsyncSession) -> int:
    added = 0
    for spec in SYSTEM_REPORTS:
        if await db.get(Report, spec["id"]):
            continue
        # columns and row_limit are defaults: a report may seed its sparkline columns
        db.add(Report(**{"columns": [], "row_limit": 500, **spec}, visibility="system", owner=None))
        added += 1
    if added:
        await db.commit()
    return added
