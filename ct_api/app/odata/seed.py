"""Seed rows for odata_views, insert-only: a row an admin has edited is never touched.

dv_ rows are a fixed list. Their keys were checked on Cloud on 2026-10-19 (count() equal
to uniqExact of the key, no Nullable key column); reporting step 90 asserts the same keys.
dv_assignment_line repeated rows until its item_pack join took item_facl / item_whse
(fixed the same day); a database seeded before then has its row disabled -- enable it on
ct-config's OData Views page.

rv_ rows need ClickHouse, so they come from seed_detail_views: a view whose only date
column, apart from the replication and maintenance stamps, is obvious gets an enabled
row with it as the window column; every other rv_ view gets a disabled row with none,
for an admin to finish in ct-config.
"""
from __future__ import annotations

import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics.ddl import REPORTING_DB
from app.models.odata_view import OdataView

log = logging.getLogger("ct_api.odata.seed")

_ORG = ["tenant_id", "company_code", "facility_code", "warehouse_code"]

# (view, kind, date_column, key_columns, enabled)
DV_SEED: list[tuple[str, str, str | None, list[str], bool]] = [
    ("dv_calendar", "dimension", None, ["calendar_date"], True),
    ("dv_item", "dimension", None, [*_ORG, "item_owner", "item_code"], True),
    ("dv_location", "dimension", None, [*_ORG, "location_code"], True),
    ("dv_employee", "dimension", None, ["tenant_id", "company_code", "facility_code", "employee_code"], True),
    ("dv_customer", "dimension", None, [*_ORG, "customer_code"], True),
    ("dv_vendor", "dimension", None, [*_ORG, "vendor_code"], True),
    ("dv_trader", "dimension", None, [*_ORG, "trader_type_code", "trader_code"], True),
    ("dv_warehouse", "dimension", None, ["tenant_id", "warehouse_key"], True),
    ("dv_parameter", "dimension", None,
     ["tenant_id", "facility_code", "carrier_code", "key", "effective_from"], True),
    ("dv_receipt_due", "dimension", None, [*_ORG, "receipt_no"], True),
    ("dv_shipment_due", "dimension", None, ["tenant_id", "company_code", "facility_code", "plan_shipment"], True),
    ("dv_putaway_backlog", "dimension", None, ["tenant_id", "task_id"], True),
    ("dv_open_assignment", "dimension", None, [*_ORG, "assignment_id"], True),
    ("dv_task", "fact", "created_date", ["tenant_id", "task_id"], True),
    ("dv_adjustment", "fact", "reference_date",
     ["tenant_id", "company_code", "facility_code", "adjustment_no", "adjustment_line"], True),
    ("dv_movement", "fact", "movement_date", [*_ORG, "movement_seq"], True),
    ("dv_shipment_line", "fact", "header_ship_date",
     ["tenant_id", "company_code", "facility_code", "shipment_no", "shipment_line"], True),
    ("dv_receipt_line", "fact", "header_scheduled_date", [*_ORG, "receipt_no", "receipt_line"], True),
    ("dv_booking", "fact", "scheduled_date", ["tenant_id", "booking_id"], True),
    ("dv_labour_session", "fact", "shift_date", [*_ORG, "session_id"], True),
    ("dv_inventory_position", "fact", "snapshot_date",
     ["snapshot_date", *_ORG, "receipt_no", "receipt_line", "pallet_seq", "pallet_line"], True),
    ("dv_pallet_position", "fact", "snapshot_date", ["snapshot_date", *_ORG, "pallet_seq"], True),
    ("dv_budget", "fact", "budget_date", [*_ORG, "section_code", "activity_code", "budget_date"], True),
    ("dv_assignment", "fact", "assign_date", [*_ORG, "assignment_id"], True),
    ("dv_assignment_line", "fact", "ship_date", [*_ORG, "assignment_id", "assignment_line"], True),
    ("dv_planned_shipment_line", "fact", "ship_date", ["tenant_id", "plan_shipment", "plan_ship_line"], True),
    ("dv_cycle_count", "fact", "created_ts", ["tenant_id", "task_id", "sequence_id"], True),
]

# Stamps every replica row carries, and the row-maintenance date most tables have:
# none of them is the date a person filters a table by.
_NOT_A_WINDOW = {"_commit_ts", "_captured_at", "as_at", "maint_date"}

DATE_COLUMNS_SQL = (
    "SELECT table, name FROM system.columns "
    "WHERE database = {db:String} AND (table LIKE 'rv\\\\_%' OR table LIKE 'dv\\\\_%') "
    "AND match(type, 'Date') ORDER BY table, position")
VIEWS_SQL = (
    "SELECT name FROM system.tables WHERE database = {db:String} "
    "AND (name LIKE 'rv\\\\_%' OR name LIKE 'dv\\\\_%') ORDER BY name")


# rv_<t> reads ct_master.<t>_current; its row count is the size of a whole read
ROWS_SQL = (
    "SELECT concat('rv_', replaceRegexpOne(name, '_current$', '')), total_rows FROM system.tables "
    "WHERE database = 'ct_master' AND name LIKE '%\\\\_current'")


async def _existing(db: AsyncSession) -> set[str]:
    return set((await db.execute(select(OdataView.view))).scalars().all())


async def seed_dimension_views(db: AsyncSession) -> int:
    have = await _existing(db)
    added = 0
    for view, kind, date_column, keys, enabled in DV_SEED:
        if view in have:
            continue
        db.add(OdataView(view=view, kind=kind, date_column=date_column,
                         key_columns=keys, enabled=enabled))
        added += 1
    await db.commit()
    return added


async def date_columns(ch_query, db_name: str = REPORTING_DB) -> dict[str, list[str]]:
    """{view: [date-typed columns]} for every rv_ / dv_ view, views without one included."""
    views = await asyncio.to_thread(ch_query, VIEWS_SQL, {"db": db_name})
    out: dict[str, list[str]] = {v: [] for (v,) in views}
    for table, name in await asyncio.to_thread(ch_query, DATE_COLUMNS_SQL, {"db": db_name}):
        out.setdefault(table, []).append(name)
    return out


async def row_counts(ch_query) -> dict[str, int]:
    """{rv_ view: rows in its replica table}; dv_ views have none (they are computed)."""
    return {v: int(n or 0) for v, n in await asyncio.to_thread(ch_query, ROWS_SQL, {})}


def window_column(columns: list[str]) -> str | None:
    candidates = [c for c in columns if c not in _NOT_A_WINDOW]
    return candidates[0] if len(candidates) == 1 else None


async def seed_detail_views(db: AsyncSession, ch_query) -> dict:
    have = await _existing(db)
    added = enabled = 0
    for view, cols in sorted((await date_columns(ch_query)).items()):
        if not view.startswith("rv_") or view in have:
            continue
        col = window_column(cols)
        db.add(OdataView(view=view, kind="detail", date_column=col, key_columns=None,
                         enabled=col is not None))
        added += 1
        enabled += col is not None
    await db.commit()
    return {"added": added, "enabled": enabled}
