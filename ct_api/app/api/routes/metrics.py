from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.db import get_db
from app.models.metric import Metric
from app.schemas.metric import MetricCreate, MetricUpdate, MetricResponse

router = APIRouter(prefix="/metrics", tags=["metrics"])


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
