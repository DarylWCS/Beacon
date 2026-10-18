"""Keep ClickHouse ct_plan.parameter_values in step with ct_config.parameters.

The budgets pattern (app/budgets/sync.py), smaller: every write commits to Postgres
with synced_at cleared, then pushes; a failed push leaves the row pending and
POST /parameters/resync finishes it. A row is marked synced only if its version did
not move during the push.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics import ch_builder
from app.models.parameter import Parameter
from app.parameters import ddl
from app.parameters.keys import KEYS, normalise

log = logging.getLogger("ct_api.parameters.sync")

_ensured: set[str] = set()


def ensure(builder) -> None:
    where = ch_builder.builder_location_key()
    if where in _ensured:
        return
    for stmt in ddl.ensure_statements():
        builder.command(stmt)
    _ensured.add(where)


def forget_ensured() -> None:
    _ensured.clear()


def to_row(p: Parameter) -> tuple:
    _, num = normalise(p.key, p.value)
    at = p.updated_at or p.created_at or datetime.now(timezone.utc)
    return (int(p.tenant_id), p.facility_code, p.carrier_code, p.key, p.value, num,
            KEYS[p.key].unit, p.effective_from, p.id, int(p.sync_version),
            1 if p.deleted_at else 0, at)


def push(builder, rows: list[Parameter]) -> str | None:
    if not rows:
        return None
    try:
        ensure(builder)
        builder.insert(ddl.TABLE, [to_row(p) for p in rows], list(ddl.COLUMNS))
    except Exception as e:  # noqa: BLE001 -- any failure leaves the rows pending
        log.warning("parameter push of %d row(s) failed: %s", len(rows), e)
        return str(e)[:2000]
    return None


async def push_and_mark(db: AsyncSession, builder, rows: list[Parameter]) -> str | None:
    snapshot = [(p.id, int(p.sync_version)) for p in rows]
    error = await asyncio.to_thread(push, builder, rows)
    if error is None:
        now = datetime.now(timezone.utc)
        for pid, version in snapshot:
            await db.execute(update(Parameter).where(
                Parameter.id == pid, Parameter.sync_version == version).values(synced_at=now))
        await db.commit()
    return error


async def resync(db: AsyncSession, builder) -> dict:
    pending = (await db.execute(select(Parameter).where(Parameter.synced_at.is_(None))
                                .order_by(Parameter.id))).scalars().all()
    error = await push_and_mark(db, builder, list(pending)) if pending else None
    return {"pushed": 0 if error else len(pending), "failed": len(pending) if error else 0,
            "error": error}


# The value the status views use when nobody has set one: today's behaviour (the
# literal 30 in dv_booking.is_on_time). Insert-only, like the budget activities.
SEED = [("arrival_tolerance_min", "30")]
SEED_FROM = date(2000, 1, 1)


async def seed_parameters(db: AsyncSession, tenant_id: int = 1) -> int:
    added = 0
    for key, value in SEED:
        exists = await db.scalar(select(Parameter.id).where(
            Parameter.tenant_id == tenant_id, Parameter.key == key).limit(1))
        if exists is None:
            db.add(Parameter(tenant_id=tenant_id, facility_code="", carrier_code="", key=key,
                             value=value, effective_from=SEED_FROM, updated_by="seed",
                             notes="Seeded: the arrival tolerance dv_booking used as a literal."))
            added += 1
    if added:
        await db.commit()
    return added
