"""Measures (kept under the historical /accumulators path).

A measure is an aggregate (COUNT, SUM, AVG, MIN, MAX, LAST, DISTINCT) over one or
more event types' fields, optionally filtered and grouped. GET /values evaluates
measures at query time from the ClickHouse <type>_raw tables; nothing maintains
running totals any more (ct-accumulator retired 2026-09-13).
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from app.db import get_db
from app.models.accumulator import Accumulator
from app.models.event_type import EventType
from app.metrics.predicate import validate, PredicateError
from app.metrics.sql import slug
from app.schemas.accumulator import AccumulatorCreate, AccumulatorUpdate, AccumulatorResponse

router = APIRouter(prefix="/accumulators", tags=["accumulators"])


async def _shared_fields(db: AsyncSession, event_sources: list[dict]) -> set[str]:
    """Slugged field names present in every event type the measure reads from --
    the only identifiers a row filter may use, since the filter is applied to each
    source table."""
    names = {s["event_type"] for s in event_sources}
    if not names:
        return set()
    result = await db.execute(
        select(EventType).options(selectinload(EventType.fields)).where(EventType.name.in_(names))
    )
    types = {et.name: et for et in result.scalars().all()}
    shared: set[str] | None = None
    for name in names:
        et = types.get(name)
        fields = {slug(f.name) for f in et.fields} if et else set()
        shared = fields if shared is None else shared & fields
    return shared or set()


async def _validate_filter(db: AsyncSession, filter_text: str, event_sources: list[dict]) -> None:
    if not filter_text or not filter_text.strip():
        return
    try:
        validate(filter_text, await _shared_fields(db, event_sources))
    except PredicateError as e:
        raise HTTPException(422, f"Invalid filter: {e}")


@router.get("", response_model=list[AccumulatorResponse])
async def list_accumulators(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Accumulator).order_by(Accumulator.created_at))
    return result.scalars().all()


@router.get("/{acc_id}", response_model=AccumulatorResponse)
async def get_accumulator(acc_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Accumulator).where(Accumulator.id == acc_id))
    acc = result.scalar_one_or_none()
    if not acc:
        raise HTTPException(404, "Accumulator not found")
    return acc


@router.post("", response_model=AccumulatorResponse, status_code=201)
async def create_accumulator(data: AccumulatorCreate, db: AsyncSession = Depends(get_db)):
    payload = data.model_dump()
    await _validate_filter(db, payload.get("filter", ""), payload.get("event_sources", []))
    acc = Accumulator(**payload)
    db.add(acc)
    await db.commit()
    await db.refresh(acc)
    return acc


@router.put("/{acc_id}", response_model=AccumulatorResponse)
async def update_accumulator(acc_id: str, data: AccumulatorUpdate, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Accumulator).where(Accumulator.id == acc_id))
    acc = result.scalar_one_or_none()
    if not acc:
        raise HTTPException(404, "Accumulator not found")
    update = data.model_dump(exclude_unset=True)
    new_filter = update.get("filter", acc.filter)
    new_sources = update.get("event_sources", acc.event_sources)
    await _validate_filter(db, new_filter or "", new_sources or [])
    for key, value in update.items():
        setattr(acc, key, value)
    await db.commit()
    await db.refresh(acc)
    return acc


@router.delete("/{acc_id}", status_code=204)
async def delete_accumulator(acc_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Accumulator).where(Accumulator.id == acc_id))
    acc = result.scalar_one_or_none()
    if not acc:
        raise HTTPException(404, "Accumulator not found")
    await db.delete(acc)
    await db.commit()
