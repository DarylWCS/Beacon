"""Record what ct-api just built, so the next check expects it (plan Phase 3).

A generated object is rebuilt legitimately -- a feed gains a column, a measure is edited --
so its hash changes. Whoever builds it records the new hash here as the expected one on
the target whose connection it was built on. Phase 1 could not, so generated drift did
not raise the alert; once builds record, it does (check.ALERT_ON_GENERATED_DRIFT).
Recording is best effort: a failure is logged and never fails the build.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import SchemaObjectState, SchemaTarget
from app.schema import introspect
from app.schema.normalise import ddl_hash

log = logging.getLogger("uvicorn.error").getChild("schema_record")


async def target_for_connection(db: AsyncSession, connection_id: str | None) -> SchemaTarget | None:
    if not connection_id:
        return None
    return (await db.execute(select(SchemaTarget).where(
        SchemaTarget.connection_id == connection_id))).scalars().first()


async def record(db: AsyncSession, target: SchemaTarget, ch, ids: list[str]) -> int:
    """Read the objects back from `ch` and store their hashes as expected on `target`.
    Objects that are not there are left alone (the check reports them). Returns how many
    were recorded. Commits."""
    if not ids:
        return 0
    live = await asyncio.to_thread(introspect.read_some, ch, ids)
    now = datetime.now(timezone.utc)
    user = getattr(ch, "user", None)
    for oid, lo in live.items():
        h = ddl_hash(lo.ddl, user)
        state = await db.get(SchemaObjectState, (target.id, oid))
        if state is None:
            state = SchemaObjectState(target_id=target.id, object_id=oid)
            db.add(state)
        state.exists, state.live_ddl, state.live_ddl_hash, state.expected_ddl_hash = True, lo.ddl, h, h
        state.status, state.checked_at = "ok", now
    await db.commit()
    return len(live)


async def record_quietly(db: AsyncSession, connection_id: str | None, ids: list[str], client_factory=None) -> None:
    """Record on the target registered for `connection_id`, if there is one, reading with
    that target's own client (a builder user may not see every system table)."""
    try:
        target = await target_for_connection(db, connection_id)
        if target is None:
            return
        if client_factory is None:
            from app.schema.targets import client_for as client_factory
        ch = await client_factory(db, target)
        await record(db, target, ch, ids)
    except Exception:  # noqa: BLE001 -- recording never fails a build
        log.exception("could not record %d built object(s) for the schema check", len(ids))
