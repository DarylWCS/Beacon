"""Keep ClickHouse ct_plan.budget_values in step with ct_config.budgets (spec D2).

Every write commits to Postgres first, with synced_at cleared, then pushes. A push
never raises to the caller: a failure leaves the rows pending, the request still
succeeds with sync.status = 'pending', and POST /budgets/resync pushes every pending
row, deletes included (plan B6, B9, B15). The copy is versioned by sync_version, so
whichever push lands last, the newest write of a key wins (B8). A row is marked synced
only if its version did not move during the push, so a write that raced a push stays
pending.

Writes go through the measure builder's client, on the server the measures are built
on (metric design D9).
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import and_, delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.budgets import ddl
from app.metrics import ch_builder
from app.metrics.ddl import METRIC_DB
from app.models.accumulator import Accumulator
from app.models.budget import Budget

log = logging.getLogger("ct_api.budgets.sync")

SOURCE_VIEW = "dv_budget"
BATCH = 1000
PURGE_AFTER = timedelta(days=30)

_ensured: set[str] = set()
_background: set[asyncio.Task] = set()


def ensure(builder) -> None:
    """Create the table and its tenant policy once per server. Raises on failure."""
    where = ch_builder.builder_location_key()
    if where in _ensured:
        return
    for stmt in ddl.ensure_statements():
        builder.command(stmt)
    _ensured.add(where)


def forget_ensured() -> None:
    """Tests, and a server known to have been rebuilt."""
    _ensured.clear()


def to_row(b: Budget) -> tuple:
    at = b.updated_at or b.created_at or datetime.now(timezone.utc)
    return (int(b.tenant_id), b.company_code, b.facility_code, b.warehouse_code, b.section_code,
            b.activity_code, b.period_type, b.period_start, Decimal(b.budget_value), b.id,
            int(b.sync_version), 1 if b.deleted_at else 0, at)


def push(builder, rows: list[Budget]) -> str | None:
    """Insert the rows' current state. Returns the error text, or None."""
    if not rows:
        return None
    try:
        ensure(builder)
        for i in range(0, len(rows), BATCH):
            builder.insert(ddl.TABLE, [to_row(b) for b in rows[i:i + BATCH]], list(ddl.COLUMNS))
    except Exception as e:  # noqa: BLE001 -- any failure leaves the rows pending
        log.warning("budget push of %d row(s) failed: %s", len(rows), e)
        return str(e)[:2000]
    return None


async def mark_synced(db: AsyncSession, pushed: list[tuple[str, int]]) -> None:
    """[(id, sync_version)] as pushed. Rows written again since stay pending."""
    now = datetime.now(timezone.utc)
    for budget_id, version in pushed:
        await db.execute(update(Budget)
                         .where(Budget.id == budget_id, Budget.sync_version == version)
                         .values(synced_at=now))
    await db.commit()


async def push_and_mark(db: AsyncSession, builder, rows: list[Budget]) -> str | None:
    snapshot = [(b.id, int(b.sync_version)) for b in rows]
    error = await asyncio.to_thread(push, builder, rows)
    if error is None:
        await mark_synced(db, snapshot)
    return error


async def budget_measure_mvs(db: AsyncSession) -> list[str]:
    """The refreshable views of live, pre-aggregated measures that read dv_budget."""
    ids = (await db.execute(select(Accumulator.id).where(
        Accumulator.source_kind == "view", Accumulator.source_view == SOURCE_VIEW,
        Accumulator.build_status == "live", Accumulator.built_mode == "preagg"))).scalars().all()
    return [f"{METRIC_DB}.agg_{i}_mv" for i in ids]


def refresh_in_background(builder, mvs: list[str]) -> asyncio.Task | None:
    """Refresh the measures now rather than at their next scheduled refresh, up to an
    hour away for a daily measure (plan B11). Fire and forget: a failure is logged."""
    if not mvs:
        return None

    def _run():
        for mv in mvs:
            try:
                problem = builder.refresh_and_wait(mv)
                if problem:
                    log.warning("refresh of %s after a budget save failed: %s", mv, problem)
            except Exception as e:  # noqa: BLE001
                log.warning("refresh of %s after a budget save failed: %s", mv, e)

    task = asyncio.create_task(asyncio.to_thread(_run))
    _background.add(task)                     # the loop keeps only a weak reference
    task.add_done_callback(_background.discard)
    return task


async def after_write(db: AsyncSession, builder, rows: list[Budget]) -> str | None:
    """Push, mark, and refresh the budget measures if the push worked."""
    error = await push_and_mark(db, builder, rows)
    if error is None:
        refresh_in_background(builder, await budget_measure_mvs(db))
    return error


async def resync(db: AsyncSession, builder) -> dict:
    """Push every pending row, then purge tombstones the copy has known for 30 days."""
    pending = (await db.execute(select(Budget).where(Budget.synced_at.is_(None))
                                .order_by(Budget.id))).scalars().all()
    error = await push_and_mark(db, builder, list(pending)) if pending else None
    cutoff = datetime.now(timezone.utc) - PURGE_AFTER
    purged = (await db.execute(delete(Budget).where(and_(
        Budget.deleted_at.is_not(None), Budget.synced_at.is_not(None),
        Budget.deleted_at < cutoff)).execution_options(synchronize_session=False))).rowcount or 0
    await db.commit()
    if error is None and pending:
        refresh_in_background(builder, await budget_measure_mvs(db))
    return {"pushed": 0 if error else len(pending), "failed": len(pending) if error else 0,
            "purged": purged, "error": error}


RECONCILE_SQL = (
    f"SELECT activity_code, period_type, period_start, sum(budget_value) "
    f"FROM {ddl.TABLE} FINAL WHERE is_deleted = 0 AND tenant_id = {{t:UInt16}} "
    f"GROUP BY activity_code, period_type, period_start")


async def reconcile(db: AsyncSession, builder, tenant_id: int) -> dict:
    """Compare Postgres and the ClickHouse copy per activity and period: the copy, not the
    spread (step 90 checks the spread)."""
    rows = (await db.execute(select(Budget).where(
        Budget.tenant_id == tenant_id, Budget.deleted_at.is_(None)))).scalars().all()
    pg: dict[tuple, Decimal] = {}
    for b in rows:
        k = (b.activity_code, b.period_type, b.period_start)
        pg[k] = pg.get(k, Decimal(0)) + Decimal(b.budget_value)
    try:
        got = await asyncio.to_thread(builder.query, RECONCILE_SQL, {"t": tenant_id})
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "periods_checked": len(pg), "mismatches": [], "error": str(e)[:2000]}
    ch = {(a, p, s): Decimal(str(v)) for a, p, s, v in got}
    mismatches = []
    for k in sorted(set(pg) | set(ch), key=lambda k: (k[0], k[1], k[2])):
        want, have = pg.get(k, Decimal(0)), ch.get(k)
        if have is None or have != want:
            mismatches.append({"activity_code": k[0], "period_type": k[1], "period_start": k[2],
                               "postgres": want, "clickhouse": have})
    return {"ok": not mismatches, "periods_checked": len(set(pg) | set(ch)),
            "mismatches": mismatches, "error": None}
