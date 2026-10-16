"""Budgets and the budget vocabulary (app/budgets).

Every write commits to Postgres, then pushes to ClickHouse (app/budgets/sync.py). A
failed push does not fail the request: the result says sync.status = 'pending' and
POST /budgets/resync finishes the job. Every route is scoped to the caller's tenant.

Design: docs/superpowers/specs/2026-10-16-budgets-in-clickhouse-design.md
Plan:   docs/superpowers/plans/2026-10-16-budgets-in-clickhouse.md
"""
from __future__ import annotations

import asyncio
import csv
import io
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.atlas.deps import current_user
from app.budgets import ddl as budget_ddl
from app.budgets import periods, service, sync
from app.clickhouse import get_ch_query
from app.db import get_db
from app.metrics.ch_builder import get_builder
from app.metrics.ddl import REPORTING_DB
from app.models.budget import KEY_COLUMNS, Budget, BudgetActivity
from app.schemas.budget import (
    BudgetActivityCreate, BudgetActivityResponse, BudgetActivityUpdate, BudgetBulkRequest,
    BudgetBulkResult, BudgetCreate, BudgetResponse, BudgetUpdate, BudgetWriteResult,
    ReconcileResult, ResyncResult, SyncStatus,
)
from app.tenancy import Scope, current_scope

router = APIRouter(prefix="/budgets", tags=["budgets"])
activities_router = APIRouter(prefix="/budget-activities", tags=["budgets"])

TEMPLATE_COLUMNS = ("company_code", "facility_code", "warehouse_code", "section_code",
                    "activity_code", "period_type", "period_start", "budget_value", "notes")


# ------------------------------------------------------------------ helpers

def _tenant(data_tenant: int | None, scope: Scope) -> int:
    if data_tenant is not None and data_tenant != scope.tenant_id:
        raise HTTPException(403, f"budgets can only be saved for your own tenant ({scope.tenant_id})")
    return scope.tenant_id


def _sync(error: str | None) -> SyncStatus:
    return SyncStatus(status="pending" if error else "synced", error=error)


def _result(b: Budget, error: str | None) -> BudgetWriteResult:
    return BudgetWriteResult(budget=BudgetResponse.model_validate(b), sync=_sync(error))


def _problem_response(problems, *, single: bool) -> HTTPException:
    """An overlap is a 409 (the data conflicts); anything else a 422 (the request is wrong)."""
    status = 409 if any(p.field == "period_start" for p in problems) else 422
    first = problems[0].message
    return HTTPException(status, {"message": first if single else f"{len(problems)} problem(s); nothing was saved",
                                  "problems": [p.model_dump() for p in problems]})


def _touch(b: Budget, user: str) -> None:
    """Every write: a new version, not yet in ClickHouse (plan B8, B9)."""
    b.sync_version = (b.sync_version or 0) + 1
    b.synced_at = None
    b.updated_by = user
    b.updated_at = datetime.now(timezone.utc)


async def _get(db: AsyncSession, budget_id: str, scope: Scope) -> Budget:
    b = await db.get(Budget, budget_id)
    if b is None or b.tenant_id != scope.tenant_id or b.deleted_at is not None:
        raise HTTPException(404, f"budget {budget_id!r} not found")
    return b


async def _by_key(db: AsyncSession, key: tuple) -> Budget | None:
    """The row with this natural key, deleted or not."""
    return (await db.execute(select(Budget).where(
        *(getattr(Budget, c) == v for c, v in zip(KEY_COLUMNS, key))))).scalar_one_or_none()


# ------------------------------------------------------------------ budgets: static paths

@router.get("/ddl", response_class=PlainTextResponse)
async def table_ddl():
    """The ClickHouse objects behind budgets, for a server ct-api has not reached (B13).
    Create ct_plan first (clickhouse/access/ct_metric_builder.sql), then run this, then
    reporting step 40."""
    return ";\n\n".join(budget_ddl.ensure_statements()) + ";\n"


@router.get("/template.csv")
async def template():
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(TEMPLATE_COLUMNS)
    w.writerow(["CLICK", "1", "01", "", "picks", "month", "2026-11-01", "250000", "whole warehouse"])
    w.writerow(["CLICK", "1", "01", "03", "pick_capacity", "week", "2026-11-02", "70000", ""])
    return Response(out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="budgets-template.csv"'})


@router.get("/warehouses")
async def warehouses(scope: Scope = Depends(current_scope), ch=Depends(get_ch_query)):
    """The tenant's warehouses for the form's picker. ClickHouse being down never blocks a
    save: `available` is false and the form falls back to free text."""
    sql = (f"SELECT company_code, facility_code, warehouse_code FROM {REPORTING_DB}.dv_warehouse "
           f"WHERE tenant_id = {{t:UInt16}} ORDER BY company_code, facility_code, warehouse_code")
    try:
        rows = await asyncio.to_thread(ch, sql, {"t": scope.tenant_id})
    except Exception as e:  # noqa: BLE001
        return {"available": False, "error": str(e)[:300], "warehouses": []}
    return {"available": True, "error": None,
            "warehouses": [{"company_code": c, "facility_code": f, "warehouse_code": w}
                           for c, f, w in rows]}


@router.post("/resync", response_model=ResyncResult)
async def resync(db: AsyncSession = Depends(get_db), builder=Depends(get_builder)):
    return await sync.resync(db, builder)


@router.get("/reconcile", response_model=ReconcileResult)
async def reconcile(db: AsyncSession = Depends(get_db), scope: Scope = Depends(current_scope),
                    builder=Depends(get_builder)):
    return await sync.reconcile(db, builder, scope.tenant_id)


@router.post("/bulk", response_model=BudgetBulkResult)
async def bulk(data: BudgetBulkRequest, dry_run: bool = Query(False),
               db: AsyncSession = Depends(get_db), scope: Scope = Depends(current_scope),
               user: str = Depends(current_user), builder=Depends(get_builder)):
    """Upsert on the natural key, all or nothing. dry_run reports what would happen."""
    tenant_id = scope.tenant_id
    for row in data.rows:
        _tenant(row.tenant_id, scope)
    cands = [service.candidate(i + 1, tenant_id, r) for i, r in enumerate(data.rows)]
    problems = await service.validate(db, cands)
    if problems:
        result = BudgetBulkResult(dry_run=dry_run, problems=problems)
        if dry_run:
            return result
        return JSONResponse(status_code=409 if any(p.field == "period_start" for p in problems) else 422,
                            content=jsonable_encoder(result))

    # Every row of the groups the file touches, deleted or not: one query per group
    # instead of one per row.
    known: dict[tuple, Budget] = {}
    for group in {c.group() for c in cands}:
        for b in (await db.execute(select(Budget).where(
                *(getattr(Budget, c) == v for c, v in zip(service.GROUP_COLUMNS, group))))).scalars():
            known[service.natural_key(b)] = b

    created = updated = unchanged = 0
    changed: list[Budget] = []
    for row, cand in zip(data.rows, cands):
        existing = known.get(cand.key())
        value = Decimal(row.budget_value)
        if existing is not None and existing.deleted_at is None:
            if Decimal(existing.budget_value) == value and (existing.notes or None) == (row.notes or None):
                unchanged += 1
                continue
            updated += 1
            if not dry_run:
                existing.budget_value, existing.notes, existing.source = value, row.notes, "upload"
                _touch(existing, user)
                changed.append(existing)
            continue
        created += 1
        if dry_run:
            continue
        if existing is not None:      # a tombstone: revive it, same id
            existing.budget_value, existing.notes, existing.source = value, row.notes, "upload"
            existing.deleted_at = None
            _touch(existing, user)
            changed.append(existing)
        else:
            b = Budget(**dict(zip(KEY_COLUMNS, cand.key())), budget_value=value, notes=row.notes,
                       source="upload", updated_by=user, sync_version=1)
            db.add(b)
            changed.append(b)
    if dry_run:
        return BudgetBulkResult(dry_run=True, created=created, updated=updated, unchanged=unchanged)
    await db.commit()
    for b in changed:
        await db.refresh(b)
    error = await sync.after_write(db, builder, changed) if changed else None
    return BudgetBulkResult(dry_run=False, created=created, updated=updated, unchanged=unchanged,
                            sync=_sync(error))


# ------------------------------------------------------------------ budgets: collection

@router.get("", response_model=list[BudgetResponse])
async def list_budgets(activity_code: str | None = None, company_code: str | None = None,
                       facility_code: str | None = None, warehouse_code: str | None = None,
                       section_code: str | None = None, period_type: str | None = None,
                       from_: date | None = Query(None, alias="from"),
                       to: date | None = Query(None, description="inclusive"),
                       unsynced: bool = False,
                       db: AsyncSession = Depends(get_db), scope: Scope = Depends(current_scope)):
    """from/to select every budget whose period overlaps [from, to], so a month row shows
    in a filter on 10-20 October."""
    q = select(Budget).where(Budget.tenant_id == scope.tenant_id, Budget.deleted_at.is_(None))
    for col, val in (("activity_code", activity_code), ("company_code", company_code),
                     ("facility_code", facility_code), ("warehouse_code", warehouse_code),
                     ("section_code", section_code), ("period_type", period_type)):
        if val is not None:
            q = q.where(getattr(Budget, col) == val)
    if to is not None:
        q = q.where(Budget.period_start <= to)
    if from_ is not None:
        q = q.where(Budget.period_start > from_ - timedelta(days=31))   # coarse; exact below
    if unsynced:
        q = q.where(Budget.synced_at.is_(None))
    rows = (await db.execute(q.order_by(Budget.period_start.desc(), Budget.warehouse_code,
                                        Budget.section_code, Budget.activity_code))).scalars().all()
    if from_ is not None:
        rows = [b for b in rows if periods.period_end(b.period_type, b.period_start) > from_]
    return rows


@router.post("", response_model=BudgetWriteResult, status_code=201)
async def create_budget(data: BudgetCreate, db: AsyncSession = Depends(get_db),
                        scope: Scope = Depends(current_scope), user: str = Depends(current_user),
                        builder=Depends(get_builder)):
    tenant_id = _tenant(data.tenant_id, scope)
    cand = service.candidate(None, tenant_id, data)
    existing = await _by_key(db, cand.key())
    if existing is not None and existing.deleted_at is None:
        raise HTTPException(409, {"message": f"this budget already exists (id {existing.id}); edit it instead",
                                  "problems": [{"row_index": None, "field": "period_start",
                                                "message": "already exists", "conflicts_with": existing.id}]})
    problems = await service.validate(db, [cand])
    if problems:
        raise _problem_response(problems, single=True)
    if existing is not None:          # a tombstone of the same key: revive it (plan Task 1.1)
        b = existing
        b.budget_value, b.notes, b.source, b.deleted_at = data.budget_value, data.notes, "manual", None
        _touch(b, user)
    else:
        b = Budget(**dict(zip(KEY_COLUMNS, cand.key())), budget_value=data.budget_value,
                   notes=data.notes, source="manual", updated_by=user, sync_version=1)
        db.add(b)
    await db.commit()
    await db.refresh(b)
    error = await sync.after_write(db, builder, [b])
    await db.refresh(b)
    return _result(b, error)


# ------------------------------------------------------------------ budgets: one row

@router.get("/{budget_id}", response_model=BudgetResponse)
async def get_budget(budget_id: str, db: AsyncSession = Depends(get_db),
                     scope: Scope = Depends(current_scope)):
    return await _get(db, budget_id, scope)


@router.put("/{budget_id}", response_model=BudgetWriteResult)
async def update_budget(budget_id: str, data: BudgetUpdate, db: AsyncSession = Depends(get_db),
                        scope: Scope = Depends(current_scope), user: str = Depends(current_user),
                        builder=Depends(get_builder)):
    b = await _get(db, budget_id, scope)
    fields = data.model_dump(exclude_unset=True)
    moved = False
    if "budget_value" in fields and fields["budget_value"] is not None \
            and Decimal(fields["budget_value"]) != Decimal(b.budget_value):
        b.budget_value, moved = fields["budget_value"], True
    if "notes" in fields and (fields["notes"] or None) != (b.notes or None):
        b.notes, moved = fields["notes"], True
    if not moved:
        return _result(b, None if b.synced_at else "not yet in ClickHouse; resync to retry")
    _touch(b, user)
    await db.commit()
    await db.refresh(b)
    error = await sync.after_write(db, builder, [b])
    await db.refresh(b)
    return _result(b, error)


@router.delete("/{budget_id}", response_model=BudgetWriteResult)
async def delete_budget(budget_id: str, db: AsyncSession = Depends(get_db),
                        scope: Scope = Depends(current_scope), user: str = Depends(current_user),
                        builder=Depends(get_builder)):
    """Soft: the row stays as a tombstone until ClickHouse has the delete (plan B6)."""
    b = await _get(db, budget_id, scope)
    b.deleted_at = datetime.now(timezone.utc)
    _touch(b, user)
    await db.commit()
    await db.refresh(b)
    error = await sync.after_write(db, builder, [b])
    await db.refresh(b)
    return _result(b, error)


# ------------------------------------------------------------------ activities

@activities_router.get("", response_model=list[BudgetActivityResponse])
async def list_activities(db: AsyncSession = Depends(get_db)):
    return (await db.execute(select(BudgetActivity).order_by(BudgetActivity.code))).scalars().all()


@activities_router.get("/{code}", response_model=BudgetActivityResponse)
async def get_activity(code: str, db: AsyncSession = Depends(get_db)):
    a = await db.get(BudgetActivity, code)
    if a is None:
        raise HTTPException(404, f"activity {code!r} not found")
    return a


@activities_router.post("", response_model=BudgetActivityResponse, status_code=201)
async def create_activity(data: BudgetActivityCreate, db: AsyncSession = Depends(get_db)):
    if await db.get(BudgetActivity, data.code):
        raise HTTPException(409, f"activity {data.code!r} already exists")
    a = BudgetActivity(**data.model_dump())
    db.add(a)
    await db.commit()
    await db.refresh(a)
    return a


@activities_router.put("/{code}", response_model=BudgetActivityResponse)
async def update_activity(code: str, data: BudgetActivityUpdate, db: AsyncSession = Depends(get_db)):
    a = await db.get(BudgetActivity, code)
    if a is None:
        raise HTTPException(404, f"activity {code!r} not found")
    for k, v in data.model_dump(exclude_unset=True).items():
        setattr(a, k, v)
    await db.commit()
    await db.refresh(a)
    return a


@activities_router.delete("/{code}", status_code=204)
async def delete_activity(code: str, db: AsyncSession = Depends(get_db)):
    a = await db.get(BudgetActivity, code)
    if a is None:
        raise HTTPException(404, f"activity {code!r} not found")
    in_use = (await db.execute(select(func.count()).select_from(Budget).where(
        Budget.activity_code == code, Budget.deleted_at.is_(None)))).scalar_one()
    if in_use:
        raise HTTPException(409, f"{in_use} budget(s) use {code!r}; delete them first")
    pending = (await db.execute(select(func.count()).select_from(Budget).where(
        Budget.activity_code == code, Budget.synced_at.is_(None)))).scalar_one()
    if pending:
        raise HTTPException(409, f"{pending} deleted budget(s) of {code!r} have not reached "
                                 f"ClickHouse yet; run Resync first")
    # Tombstones still reference the code (FK); they go with it once synced.
    await db.execute(Budget.__table__.delete().where(Budget.activity_code == code,
                                                     Budget.deleted_at.is_not(None),
                                                     Budget.synced_at.is_not(None)))
    await db.delete(a)
    await db.commit()
