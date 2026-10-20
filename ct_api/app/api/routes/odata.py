"""ct-odata's settings: exposed views (ct-config), and the internal feeds ct-odata reads.

Design: docs/superpowers/specs/2026-10-19-control-tower-odata-api-design.md.
"""
import logging
import os

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import app.config
from app.api.routes.connections import designated_odata_connection
from app.clickhouse import get_ch_query
from app.db import get_db
from app.metrics.ddl import group_columns
from app.metrics.definition import normalise_breakdowns
from app.metrics.tz import tenant_tz
from app.models.accumulator import Accumulator
from app.models.odata_view import OdataView
from app.odata import check as odata_check
from app.odata.seed import date_columns, row_counts, seed_detail_views
from app.odata.tenant import tenant_of
from app.schemas.odata import (
    OdataCandidate, OdataCheckIn, OdataViewIn, OdataViewOut, check_view_row,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/odata", tags=["odata"])


def _check_internal(token: str | None) -> None:
    internal_token = app.config.settings.internal_token
    if not internal_token or token != internal_token:
        raise HTTPException(401, "invalid internal token")


def _out(r: OdataView) -> OdataViewOut:
    return OdataViewOut(view=r.view, kind=r.kind, date_column=r.date_column,
                        key_columns=r.key_columns, enabled=r.enabled,
                        created_at=r.created_at, updated_at=r.updated_at)


@router.get("/info")
async def info():
    """What ct-config shows people: the address Power BI and Excel open."""
    return {"public_url": os.getenv("ODATA_PUBLIC_URL", "http://localhost:8004/odata/v1").rstrip("/")}


# NOTE: static paths must be declared before /views/{view}.

@router.get("/views", response_model=list[OdataViewOut])
async def list_views(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(OdataView).order_by(OdataView.view))).scalars().all()
    return [_out(r) for r in rows]


@router.get("/views/candidates", response_model=list[OdataCandidate])
async def list_candidates(db: AsyncSession = Depends(get_db), ch_query=Depends(get_ch_query)):
    """Every rv_ / dv_ view in ct_reporting with its date-typed columns, for the UI."""
    try:
        cols = await date_columns(ch_query)
        rows = await row_counts(ch_query)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"could not read ct_reporting from ClickHouse: {e}")
    have = set((await db.execute(select(OdataView.view))).scalars().all())
    return [OdataCandidate(view=v, date_columns=c, configured=v in have, rows=rows.get(v))
            for v, c in sorted(cols.items())]


@router.post("/views/seed-detail")
async def seed_detail(db: AsyncSession = Depends(get_db), ch_query=Depends(get_ch_query)):
    """Add a row for every rv_ view that has none (insert-only)."""
    try:
        return await seed_detail_views(db, ch_query)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"could not read ct_reporting from ClickHouse: {e}")


@router.get("/views/{view}", response_model=OdataViewOut)
async def get_view(view: str, db: AsyncSession = Depends(get_db)):
    row = await db.get(OdataView, view)
    if row is None:
        raise HTTPException(404, "OData view not found")
    return _out(row)


@router.put("/views/{view}", response_model=OdataViewOut)
async def put_view(view: str, data: OdataViewIn, db: AsyncSession = Depends(get_db)):
    try:
        check_view_row(view, data)
    except ValueError as e:
        raise HTTPException(422, str(e))
    row = await db.get(OdataView, view)
    if row is None:
        row = OdataView(view=view)
        db.add(row)
    row.kind, row.date_column = data.kind, data.date_column
    row.key_columns, row.enabled = data.key_columns, data.enabled
    await db.commit()
    await db.refresh(row)
    return _out(row)


@router.delete("/views/{view}", status_code=204)
async def delete_view(view: str, db: AsyncSession = Depends(get_db)):
    row = await db.get(OdataView, view)
    if row is None:
        raise HTTPException(404, "OData view not found")
    await db.delete(row)
    await db.commit()


@router.get("/resolved", include_in_schema=False)
async def resolved(x_internal_token: str | None = Header(None), db: AsyncSession = Depends(get_db)):
    """Internal feed for ct-odata: its tenant, the exposed views and every measure's key."""
    _check_internal(x_internal_token)
    conn = await designated_odata_connection(db)
    user = (conn.params or {}).get("user", "") if conn else None
    tenant_id, problem = await tenant_of(db, user)
    views = (await db.execute(select(OdataView).order_by(OdataView.view))).scalars().all()
    measures = (await db.execute(select(Accumulator).order_by(Accumulator.id))).scalars().all()
    return {
        "clickhouse_user": user,
        "tenant_id": tenant_id,
        "tenant_problem": problem,
        "tenant_tz": await tenant_tz(db),
        "views": [{"view": v.view, "kind": v.kind, "date_column": v.date_column,
                   "key_columns": v.key_columns, "enabled": v.enabled} for v in views],
        "measures": [_measure(m) for m in measures],
    }


def _measure(m: Accumulator) -> dict:
    breakdowns = normalise_breakdowns(m.group_by, slug_fields=m.source_kind == "event")
    return {"id": m.id, "view": f"kv_{m.id}", "display_name": m.display_name,
            "key_columns": [c for c in group_columns(breakdowns, m.type) if c != "bucket_date"]}


@router.post("/check", include_in_schema=False, status_code=204)
async def post_check(data: OdataCheckIn, x_internal_token: str | None = Header(None),
                     db: AsyncSession = Depends(get_db)):
    """ct-odata's nightly result: raises or clears the Beacon alert odata-catalog-check."""
    _check_internal(x_internal_token)
    await odata_check.record(db, data.model_dump())


@router.get("/check")
async def get_check(db: AsyncSession = Depends(get_db)):
    return await odata_check.last_result(db)
