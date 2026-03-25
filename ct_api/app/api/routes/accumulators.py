from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.db import get_db
from app.models.accumulator import Accumulator
from app.schemas.accumulator import AccumulatorCreate, AccumulatorUpdate, AccumulatorResponse

router = APIRouter(prefix="/accumulators", tags=["accumulators"])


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
    acc = Accumulator(**data.model_dump())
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
    for key, value in data.model_dump(exclude_unset=True).items():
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
