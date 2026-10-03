"""Measures (kept under the historical /accumulators path).

A measure is one aggregate of one column from one source, with a filter. Saving one
builds the ClickHouse view ct_reporting.kv_<id> (app/metrics/builder.py), which Beacon's
GET /values and Power BI both read. A definition that can never build is refused with
422 and nothing is stored; a build that ClickHouse rejects is stored with
build_status = 'error' and the old view left in place.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clickhouse import get_ch_query
from app.db import get_db
from app.metrics import builder as mb
from app.metrics.ch_builder import get_builder
from app.metrics.definition import MEASURE_NUMBER_FIELDS, bump_version
from app.models.accumulator import Accumulator
from app.models.metric import Metric
from app.schemas.accumulator import (
    AccumulatorCreate, AccumulatorDefinition, AccumulatorResponse, AccumulatorUpdate,
)

router = APIRouter(prefix="/accumulators", tags=["accumulators"])

_DEFINITION_FIELDS = tuple(AccumulatorDefinition.model_fields)


def _response(acc: Accumulator, referenced: set[str]) -> AccumulatorResponse:
    r = AccumulatorResponse.model_validate(acc)
    r.effective_preaggregate = mb.effective_preaggregate(acc, referenced)
    r.effective_refresh_minutes = mb.effective_refresh_minutes(acc) if r.effective_preaggregate else None
    return r


def _stored(defn: AccumulatorDefinition) -> dict:
    """The definition as it is stored on the row (group_by as [{field, as}])."""
    return defn.model_dump(by_alias=True, exclude={"id"})


async def _get(db: AsyncSession, acc_id: str) -> Accumulator:
    acc = (await db.execute(select(Accumulator).where(Accumulator.id == acc_id))).scalar_one_or_none()
    if not acc:
        raise HTTPException(404, "Measure not found")
    return acc


async def _name_taken(db: AsyncSession, name: str, own_id: str) -> None:
    """Display names become Power BI measure names, so they are unique among measures.
    A metric may share a measure's name; the DAX export suffixes the measure (Task 16)."""
    lowered = name.strip().lower()
    clash = (await db.execute(select(Accumulator.id).where(
        func.lower(Accumulator.display_name) == lowered, Accumulator.id != own_id))).first()
    if clash:
        raise HTTPException(409, f"The name {name!r} is already used by {clash[0]!r}. "
                                 f"Names must be unique.")


async def _validate(db: AsyncSession, ch, acc) -> None:
    try:
        await mb.validate_definition(db, ch, acc)
    except mb.DefinitionError as e:
        raise HTTPException(422, str(e))
    except Exception as e:  # noqa: BLE001 -- the catalogue lives in ClickHouse
        raise HTTPException(503, f"ClickHouse unreachable, so the measure cannot be checked: {e}")


# ------------------------------------------------------------------ read

@router.get("", response_model=list[AccumulatorResponse])
async def list_accumulators(db: AsyncSession = Depends(get_db)):
    referenced = await mb.referenced_measure_ids(db)
    rows = (await db.execute(select(Accumulator).order_by(Accumulator.created_at))).scalars().all()
    return [_response(a, referenced) for a in rows]


@router.get("/sources")
async def list_sources(fresh: bool = False, db: AsyncSession = Depends(get_db), ch=Depends(get_ch_query)):
    """What a measure can read: dv_ and rv_ views, then event types, with their columns."""
    try:
        return await mb.list_sources(db, ch, fresh=fresh)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"ClickHouse unreachable: {e}")


@router.post("/preview")
async def preview_measure(data: AccumulatorCreate, db: AsyncSession = Depends(get_db),
                          ch=Depends(get_ch_query), builder=Depends(get_builder)):
    """Build nothing: return the SQL, the first rows and the last 7 days total."""
    acc = Accumulator(**_stored(data), id=data.id)
    try:
        return await mb.preview(db, acc, builder, ch)
    except mb.DefinitionError as e:
        raise HTTPException(422, str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"ClickHouse rejected the preview: {e}")


@router.post("/build")
async def build_all(ids: str | None = Query(default=None, description="Comma-separated ids; all when omitted"),
                    db: AsyncSession = Depends(get_db), ch=Depends(get_ch_query),
                    builder=Depends(get_builder)):
    wanted = [i.strip() for i in ids.split(",") if i.strip()] if ids else None
    return await mb.build_many(db, builder, ch, wanted)


@router.get("/{acc_id}", response_model=AccumulatorResponse)
async def get_accumulator(acc_id: str, db: AsyncSession = Depends(get_db)):
    return _response(await _get(db, acc_id), await mb.referenced_measure_ids(db))


@router.get("/{acc_id}/ddl", response_class=PlainTextResponse)
async def get_ddl(acc_id: str, db: AsyncSession = Depends(get_db), ch=Depends(get_ch_query)):
    acc = await _get(db, acc_id)
    try:
        return ";\n\n".join(await mb.ddl_statements(db, acc, ch)) + ";\n"
    except mb.DefinitionError as e:
        raise HTTPException(422, str(e))


@router.get("/{acc_id}/reconcile")
async def reconcile_measure(acc_id: str, days: int = Query(default=30, ge=1, le=366),
                            db: AsyncSession = Depends(get_db), ch=Depends(get_ch_query),
                            builder=Depends(get_builder)):
    acc = await _get(db, acc_id)
    try:
        return await mb.reconcile(db, acc, builder, ch, days)
    except mb.DefinitionError as e:
        raise HTTPException(422, str(e))


# ------------------------------------------------------------------ write

@router.post("", response_model=AccumulatorResponse, status_code=201)
async def create_accumulator(data: AccumulatorCreate, db: AsyncSession = Depends(get_db),
                             ch=Depends(get_ch_query), builder=Depends(get_builder)):
    if (await db.execute(select(Accumulator.id).where(Accumulator.id == data.id))).first():
        raise HTTPException(409, f"A measure with id {data.id!r} already exists")
    await _name_taken(db, data.display_name, data.id)
    acc = Accumulator(**_stored(data), id=data.id)
    await _validate(db, ch, acc)
    db.add(acc)
    await db.commit()
    await mb.build_measure(db, acc, builder, ch)
    await db.refresh(acc)
    return _response(acc, await mb.referenced_measure_ids(db))


@router.put("/{acc_id}", response_model=AccumulatorResponse)
async def update_accumulator(acc_id: str, data: AccumulatorUpdate, db: AsyncSession = Depends(get_db),
                             ch=Depends(get_ch_query), builder=Depends(get_builder)):
    acc = await _get(db, acc_id)
    current = {f: getattr(acc, f) for f in _DEFINITION_FIELDS}
    merged = {**current, **data.model_dump(exclude_unset=True, by_alias=True)}
    try:
        defn = AccumulatorDefinition.model_validate(merged)
    except ValueError as e:
        raise HTTPException(422, str(e))
    stored = _stored(defn)
    changed = {f for f in _DEFINITION_FIELDS if stored[f] != current[f]}
    if "display_name" in changed:
        await _name_taken(db, defn.display_name, acc_id)

    probe = Accumulator(**stored, id=acc_id)
    await _validate(db, ch, probe)
    for f in changed:
        setattr(acc, f, stored[f])
    bump_version(acc, changed, MEASURE_NUMBER_FIELDS)
    await db.commit()
    await mb.build_measure(db, acc, builder, ch)
    await db.refresh(acc)
    return _response(acc, await mb.referenced_measure_ids(db))


@router.post("/{acc_id}/build", response_model=AccumulatorResponse)
async def build_one(acc_id: str, db: AsyncSession = Depends(get_db), ch=Depends(get_ch_query),
                    builder=Depends(get_builder)):
    acc = await _get(db, acc_id)
    await mb.build_measure(db, acc, builder, ch)
    await db.refresh(acc)
    return _response(acc, await mb.referenced_measure_ids(db))


@router.delete("/{acc_id}", status_code=204)
async def delete_accumulator(acc_id: str, db: AsyncSession = Depends(get_db),
                             builder=Depends(get_builder)):
    acc = await _get(db, acc_id)
    users = await mb.metrics_using(db, acc_id)
    if users:
        raise HTTPException(409, f"Used by metrics: {', '.join(users)}. Change or delete those first.")
    try:
        await mb.drop_measure(db, acc, builder)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"Could not drop the measure's ClickHouse objects: {e}")
    await db.delete(acc)
    await db.commit()
    from app.metrics.catalog import regenerate
    await regenerate(db, builder)
