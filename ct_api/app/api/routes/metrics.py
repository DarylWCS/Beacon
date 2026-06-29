from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.db import get_db
from app.models.metric import Metric
from app.models.accumulator import Accumulator
from app.schemas.metric import MetricCreate, MetricUpdate, MetricResponse
from app.metrics.formula import referenced_accumulator_ids, FormulaError

router = APIRouter(prefix="/metrics", tags=["metrics"])


async def _validate_formula(db: AsyncSession, formula: str):
    try:
        ids = referenced_accumulator_ids(formula)
    except FormulaError as e:
        raise HTTPException(422, f"Invalid formula: {e}")
    if ids:
        rows = (await db.execute(select(Accumulator.id).where(Accumulator.id.in_(ids)))).scalars().all()
        missing = ids - set(rows)
        if missing:
            raise HTTPException(422, f"Formula references unknown accumulators: {sorted(missing)}")


@router.get("", response_model=list[MetricResponse])
async def list_metrics(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Metric).order_by(Metric.created_at))
    return result.scalars().all()


@router.get("/{metric_id}", response_model=MetricResponse)
async def get_metric(metric_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Metric).where(Metric.id == metric_id))
    m = result.scalar_one_or_none()
    if not m:
        raise HTTPException(404, "Metric not found")
    return m


@router.post("", response_model=MetricResponse, status_code=201)
async def create_metric(data: MetricCreate, db: AsyncSession = Depends(get_db)):
    await _validate_formula(db, data.formula)
    existing = (await db.execute(select(Metric).where(Metric.id == data.id))).scalar_one_or_none()
    if existing:
        raise HTTPException(409, f"A metric with id {data.id!r} already exists")
    dump = data.model_dump()
    if dump.get("thresholds"):
        dump["thresholds"] = data.thresholds.model_dump() if data.thresholds else None
    if dump.get("benchmarks"):
        dump["benchmarks"] = [b.model_dump() for b in data.benchmarks]
    m = Metric(**dump)
    db.add(m)
    await db.commit()
    await db.refresh(m)
    return m


@router.put("/{metric_id}", response_model=MetricResponse)
async def update_metric(metric_id: str, data: MetricUpdate, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Metric).where(Metric.id == metric_id))
    m = result.scalar_one_or_none()
    if not m:
        raise HTTPException(404, "Metric not found")
    update_data = data.model_dump(exclude_unset=True)
    if "formula" in update_data:
        await _validate_formula(db, update_data["formula"])
    if "thresholds" in update_data and data.thresholds:
        update_data["thresholds"] = data.thresholds.model_dump()
    if "benchmarks" in update_data and data.benchmarks:
        update_data["benchmarks"] = [b.model_dump() for b in data.benchmarks]
    for key, value in update_data.items():
        setattr(m, key, value)
    await db.commit()
    await db.refresh(m)
    return m


@router.delete("/{metric_id}", status_code=204)
async def delete_metric(metric_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Metric).where(Metric.id == metric_id))
    m = result.scalar_one_or_none()
    if not m:
        raise HTTPException(404, "Metric not found")
    await db.delete(m)
    await db.commit()
