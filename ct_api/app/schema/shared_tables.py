"""Several cdc feeds may write one target table.

The CSnx ship feeds write the plan tables (3 Nov 2026): a planned shipment moves from
SCWT_PLAN_SHIP_* to SCWT_SHIP_* when it ships, and both files land in
ct_master.scwt_plan_ship_*. The writers already cope -- each feed's ensure() runs
CREATE TABLE IF NOT EXISTS and adds the columns it maps, so the table ends up with the
union of the feeds' columns. What has to be one-per-table rather than one-per-feed is
everything ct-api makes from target_table: the build, the rv_/rh_ views and the registry.

Feeds share a table only if they agree on its sorting key and on the type of every
column they both map; otherwise one feed's rows would not fit the other's table.
See docs/superpowers/plans/2026-11-03-ship-into-plan-tables.md (Task 2).
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.batch_feed import BatchFeed


def target_key(feed) -> tuple[str, str, str]:
    return (feed.target_connection_id or "", feed.target_schema, feed.target_table)


def owner_order(feed) -> tuple:
    """Oldest feed first: it owns the table's objects in the registry. A feed not yet
    flushed (no created_at) sorts last; timestamps, so aware and naive values compare."""
    ts = feed.created_at
    return (ts is None, ts.timestamp() if isinstance(ts, datetime) else 0.0, feed.id)


async def feeds_on_table(db: AsyncSession, connection_id: str | None, schema: str, table: str,
                         exclude: str | None = None) -> list[BatchFeed]:
    """The enabled cdc feeds writing `schema.table` on that connection, oldest first."""
    rows = (await db.execute(
        select(BatchFeed).options(selectinload(BatchFeed.columns)).where(
            BatchFeed.load_mode == "cdc", BatchFeed.enabled.is_(True),
            BatchFeed.target_schema == schema, BatchFeed.target_table == table)
    )).scalars().all()
    rows = [f for f in rows if (f.target_connection_id or "") == (connection_id or "") and f.id != exclude]
    return sorted(rows, key=owner_order)


def _norm_type(t: str | None) -> str:
    return " ".join(str(t or "").upper().split())


def conflicts(primary_key: list[str], columns: list[dict], other: BatchFeed) -> list[str]:
    """Why a feed with this key and these columns cannot share `other`'s table.

    `columns` are dicts with target_column, target_type, nullable. Key columns are never
    Nullable in ClickHouse whatever the feed says, so their nullability is not compared.
    """
    out: list[str] = []
    if list(primary_key or []) != list(other.primary_key_columns or []):
        out.append(f"primary key {list(primary_key or [])} differs from {other.name}'s "
                   f"{list(other.primary_key_columns or [])}")
    theirs = {c.target_column: c for c in other.columns}
    keys = set(primary_key or [])
    for c in columns:
        o = theirs.get(c["target_column"])
        if o is None:
            continue
        if _norm_type(c.get("target_type")) != _norm_type(o.target_type):
            out.append(f"column {c['target_column']} is {c.get('target_type')} here and "
                       f"{o.target_type} on {other.name}")
        elif c["target_column"] not in keys and bool(c.get("nullable", True)) != bool(o.nullable):
            out.append(f"column {c['target_column']} is {'nullable' if c.get('nullable', True) else 'not nullable'} "
                       f"here and {'nullable' if o.nullable else 'not nullable'} on {other.name}")
    return out


async def check_can_share(db: AsyncSession, *, feed_id: str | None, connection_id: str | None,
                          schema: str, table: str, primary_key: list[str], columns: list[dict]) -> list[str]:
    """Every conflict with the other enabled cdc feeds on the same table (empty = fine)."""
    out: list[str] = []
    for other in await feeds_on_table(db, connection_id, schema, table, exclude=feed_id):
        out += conflicts(primary_key, columns, other)
    return out
