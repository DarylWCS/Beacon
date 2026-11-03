"""Build generated objects from ct-api (plan Phase 3).

`build_feed`: a cdc feed's six objects on the feed's own ClickHouse connection -- the
replica tables and views the writers would make, the rv_/rh_ views reporting step 10 used
to make, and the tenant_scope policies step 70 used to make -- then records their hashes
for the schema check. Saving or enabling a cdc feed runs it in the background, which is
the "feed save creates everything" Daryl asked for on 4 Oct. The writers keep running
their own ensure(); it is the same DDL (tests/test_generator_parity.py), so whichever
runs first wins and the other is a no-op.

`build_event_type`: an event type's tables, as ct_writer would. `rebuild`: one generated
object, by building everything its origin owns.
"""
from __future__ import annotations

import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.app_setting import EVENT_CH_KEY, AppSetting
from app.models.batch_feed import BatchFeed
from app.models.connection import Connection
from app.models.event_type import EventType
from app.models.schema import SchemaObject
from app.schema import record, registry, shared_tables
from app.schema.generators import events as ev_gen
from app.schema.generators import replica, reporting_views, tenant_scope
from app.schema.targets import TargetClient, TargetError, connection_params

log = logging.getLogger("uvicorn.error").getChild("schema_build")


class BuildError(Exception):
    pass


async def event_connection_id(db: AsyncSession) -> str | None:
    row = await db.get(AppSetting, EVENT_CH_KEY)
    return row.value if row and row.value else None


async def client_for_connection(db: AsyncSession, connection_id: str | None) -> TargetClient:
    if not connection_id:
        raise BuildError("no ClickHouse connection: the feed names none and no event connection is designated")
    conn = await db.get(Connection, connection_id)
    if conn is None:
        raise BuildError(f"connection {connection_id} does not exist")
    try:
        return await asyncio.to_thread(TargetClient, connection_params(conn))
    except TargetError as e:
        raise BuildError(str(e)) from e


async def _feed(db: AsyncSession, feed_id: str) -> BatchFeed | None:
    return (await db.execute(select(BatchFeed).options(selectinload(BatchFeed.columns))
                             .where(BatchFeed.id == feed_id))).scalars().first()


def feed_is_built_here(feed: BatchFeed) -> bool:
    return feed.load_mode == "cdc" and feed.enabled and feed.target_type == "clickhouse" \
        and bool(feed.columns) and bool(feed.primary_key_columns)


async def build_feed(db: AsyncSession, feed: BatchFeed, say=lambda _: None, ch=None) -> dict:
    """Build the objects of the feed's target table and record them. When other enabled cdc
    feeds write the same table (shared_tables.py), each of them is built too, so the table
    holds every feed's columns before the views over it are made once. Returns what was
    built and what was not."""
    connection_id = feed.target_connection_id or await event_connection_id(db)
    ch = ch or await client_for_connection(db, connection_id)
    others = await shared_tables.feeds_on_table(db, feed.target_connection_id, feed.target_schema,
                                                feed.target_table, exclude=feed.id)
    group = sorted([feed, *others], key=shared_tables.owner_order)
    feeds = [replica.feed_from_row(g) for g in group]

    def run() -> tuple[list, list[str]]:
        built: dict[str, object] = {}
        for f in feeds:
            for s in replica.build(ch, f, say):
                built.setdefault(s.id, s)
        # The rv_/rh_ views read the live columns, so one pass after every feed has added
        # its own covers them all; rh_ exists if any feed keeps history.
        views, missing = reporting_views.build(ch, next((f for f in feeds if f.keep_history), feeds[0]), say)
        tables = [f"{s.database}.{s.name}" for s in built.values() if s.kind == "table"]
        policies = tenant_scope.build(ch, tables, say)
        return list(built.values()) + views + policies, missing
    built, missing = await asyncio.to_thread(run)
    # A new feed's objects are not in the registry until it is synced, and the objects
    # panel lists registered objects only (found in the live test, 20 Oct 2026).
    await registry.sync(db)
    await record.record_quietly(db, connection_id, [s.id for s in built])
    return {"feed": feed.id, "built": [s.id for s in built], "missing_sources": missing}


async def build_feed_by_id(session_factory, feed_id: str) -> None:
    """The background build after a feed save. Never raises: a failure is logged, and the
    feed's objects panel shows what is missing."""
    try:
        async with session_factory() as db:
            feed = await _feed(db, feed_id)
            if feed is None or not feed_is_built_here(feed):
                return
            result = await build_feed(db, feed)
            log.info("built the ClickHouse objects of feed %s: %d object(s)", feed.name, len(result["built"]))
    except Exception:  # noqa: BLE001
        log.exception("could not build the ClickHouse objects of feed %s", feed_id)


async def build_event_type_by_id(session_factory, event_type_id: str) -> None:
    """The background build after an event type save, as for a feed."""
    try:
        async with session_factory() as db:
            et = (await db.execute(select(EventType).options(selectinload(EventType.fields))
                                   .where(EventType.id == event_type_id))).scalars().first()
            if et is not None:
                await build_event_type(db, et)
    except Exception:  # noqa: BLE001
        log.exception("could not build the ClickHouse objects of event type %s", event_type_id)


_BACKGROUND: set[asyncio.Task] = set()


def schedule_build(kind: str, ref: str) -> None:
    """Build in the background after a save: `feed` or `event_type`. The save itself has
    already committed and returns at once; the objects panel shows the result."""
    from app.db import async_session
    run = build_feed_by_id if kind == "feed" else build_event_type_by_id
    task = asyncio.get_running_loop().create_task(run(async_session, ref))
    _BACKGROUND.add(task)                       # keep a reference until it finishes
    task.add_done_callback(_BACKGROUND.discard)


def get_build_scheduler():
    """FastAPI dependency; tests replace it with a no-op."""
    return schedule_build


async def build_event_type(db: AsyncSession, et: EventType, say=lambda _: None, ch=None) -> dict:
    connection_id = await event_connection_id(db)
    ch = ch or await client_for_connection(db, connection_id)
    built = await asyncio.to_thread(ev_gen.build, ch, et, ev_gen.EVENTS_DB, say)
    tables = [f"{s.database}.{s.name}" for s in built if s.kind == "table"]
    policies = await asyncio.to_thread(tenant_scope.build, ch, tables, say)
    ids = [s.id for s in built + policies]
    await registry.sync(db)
    await record.record_quietly(db, connection_id, ids)
    return {"event_type": et.name, "built": ids}


async def rebuild(db: AsyncSession, obj: SchemaObject, say=lambda _: None) -> dict:
    """Rebuild a generated object by building everything its origin owns."""
    if obj.origin == "feed":
        feed = await _feed(db, obj.origin_ref or "")
        if feed is None:
            raise BuildError(f"feed {obj.origin_ref} no longer exists")
        return await build_feed(db, feed, say)
    if obj.origin == "event":
        et = (await db.execute(select(EventType).options(selectinload(EventType.fields))
                               .where(EventType.id == obj.origin_ref))).scalars().first()
        if et is None:
            raise BuildError(f"event type {obj.origin_ref} no longer exists")
        return await build_event_type(db, et, say)
    if obj.origin == "measure":
        from app.metrics.builder import build_measure
        from app.metrics.catalog import regenerate
        from app.clickhouse import ch_query
        from app.metrics.ch_builder import Builder
        from app.models.accumulator import Accumulator
        if obj.origin_ref:
            acc = await db.get(Accumulator, obj.origin_ref)
            if acc is None:
                raise BuildError(f"measure {obj.origin_ref} no longer exists")
            await build_measure(db, acc, Builder(), ch_query)
            return {"measure": acc.id, "build_status": acc.build_status, "error": acc.build_error}
        await regenerate(db, Builder())
        return {"support_views": True}
    if obj.origin == "tenant":
        connection_id = await event_connection_id(db)
        ch = await client_for_connection(db, connection_id)
        built = await asyncio.to_thread(tenant_scope.build, ch, [obj.origin_ref], say)
        await record.record_quietly(db, connection_id, [s.id for s in built])
        return {"built": [s.id for s in built]}
    raise BuildError(f"{obj.id} is a {obj.origin} object; ct-api does not build it")


async def reporting_views_all(db: AsyncSession, ch) -> tuple[list, list[str], int]:
    """Every enabled cdc feed's rv_/rh_ statements on `ch` (reporting step 10)."""
    feeds = (await db.execute(select(BatchFeed).where(
        BatchFeed.load_mode == "cdc", BatchFeed.enabled.is_(True)))).scalars().all()
    # One rv_/rh_ pair per target table, however many feeds write it (shared_tables.py);
    # rh_ when any of them keeps history.
    by_table: dict[tuple[str, str], BatchFeed] = {}
    for f in sorted(feeds, key=shared_tables.owner_order):
        key = (f.target_schema, f.target_table)
        if key not in by_table or (f.keep_history and not by_table[key].keep_history):
            by_table[key] = f
    tables = [by_table[k] for k in sorted(by_table)]

    def run():
        stmts, missing = [], []
        for f in tables:
            s, m = reporting_views.statements(ch, f)
            stmts += s
            missing += m
        return stmts, missing
    stmts, missing = await asyncio.to_thread(run)
    return stmts, missing, len(feeds)
